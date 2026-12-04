"""Monthly security report (PDF) for the owner and the insurer.

Summarises one calendar month (site time zone): monitoring coverage per
sensor, every security incident with response times, text/call alerts,
training drills, after-hours and crew activity, false alarms against the
monthly limit, and verification of the tamper-evident log. Generated on
demand from the dashboard, and automatically for the previous month on the
1st (saved under reports/monthly/ next to the evidence database).
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import statistics
import time
from pathlib import Path

from . import __version__
from .pdf import BOLD, REG, Doc, text_width

HEARTBEAT_S = 300


class MonthlyError(ValueError):
    pass


def month_bounds(month: str, tz) -> tuple[float, float, str]:
    try:
        y, m = (int(x) for x in month.split("-"))
        start = dt.datetime(y, m, 1, tzinfo=tz)
    except (ValueError, TypeError) as e:
        raise MonthlyError("month must look like 2026-12") from e
    end = dt.datetime(y + (m == 12), 1 if m == 12 else m + 1, 1, tzinfo=tz)
    return start.timestamp(), end.timestamp(), start.strftime("%B %Y")


def _fmt(t, tz, f="%b %d %H:%M"):
    return dt.datetime.fromtimestamp(t, tz).strftime(f) if t else "-"


def _dur(seconds: float) -> str:
    if seconds is None:
        return "-"
    if seconds < 90:
        return f"{seconds:.0f} s"
    if seconds < 5400:
        return f"{seconds / 60:.0f} min"
    return f"{seconds / 3600:.1f} h"


def coverage(store, monitors, t0: float, t1: float, now: float) -> list[dict]:
    beats = store.heartbeats_between(t0, t1)
    out = []
    for m in monitors:
        mine = [b for b in beats if b["monitor"] == m.name]
        if not mine:
            out.append({"sensor": m.name, "zone": m.zone, "coverage": None, "hours": 0.0, "longest_gap": None})
            continue
        first, last_t = mine[0]["t"], min(t1, now)
        # one report is due every 5 minutes from the first one up to now (or month end)
        expected = max(1, int((last_t - first) / HEARTBEAT_S + 0.5))
        online = sum(1 for b in mine if b["online"])
        # longest stretch without an "online" heartbeat (sensor down or FobGuard not running)
        gap, prev = 0.0, first
        for b in mine:
            if b["online"]:
                gap = max(gap, b["t"] - prev - HEARTBEAT_S)
                prev = b["t"]
        gap = max(gap, last_t - prev - HEARTBEAT_S)
        out.append({"sensor": m.name, "zone": m.zone, "coverage": min(1.0, online / expected),
                    "hours": online * HEARTBEAT_S / 3600, "longest_gap": gap if gap >= 60 else 0.0})
    return out


def build_monthly_report(engine, month: str, generated_by: str) -> dict:
    store = engine.store
    if store is None or engine.data_dir is None:
        raise MonthlyError("Monthly reports need the evidence database")
    cfg = engine.cfg
    tz = cfg.site.tz()
    t0, t1, title = month_bounds(month, tz)
    now = time.time()
    if t0 > now:
        raise MonthlyError("That month hasn't started yet")
    names = engine.names
    who = (generated_by or "staff")[:60]

    incs = store.incidents_between(t0, t1)
    for i in incs:
        i["drill"] = json.loads(i["drill"]) if i.get("drill") else None
    real = [i for i in incs if not i["drill"] and i["severity"] in ("medium", "high", "critical")]
    drills = [i for i in incs if i["drill"]]
    sev = {s: sum(1 for i in real if i["severity"] == s) for s in ("critical", "high", "medium")}
    verdicts = {v: sum(1 for i in real if (i["verdict"] or "unreviewed") == v) for v in ("real", "false_alarm", "unreviewed")}
    acks = [i["acknowledged_at"] - i["opened"] for i in real if i["acknowledged_at"]]
    notes = store.detections_between(t0, t1, ("notification",))
    for n in notes:
        n["details"] = json.loads(n["details"] or "{}")
    real_ids = {i["id"] for i in real}
    sent = [n for n in notes if n["incident_id"] in real_ids and n["details"].get("ok")]
    failed = [n for n in notes if n["incident_id"] in real_ids and n["details"].get("ok") is False]
    escalated = {n["incident_id"] for n in sent if str(n["details"].get("step", "")).startswith("step 3")}
    after = [d for d in store.detections_between(t0, t1, ("after_hours_activity", "stored_key_responding"))
             if d["monitor"] != "drill"]                     # drills are reported separately
    crews = store.detections_between(t0, t1, ("crew_mode",))
    for c in crews:
        c["details"] = json.loads(c["details"] or "{}")
    crew_sessions = [c for c in crews if "until" in c["details"]]
    cov = coverage(store, cfg.monitors, t0, t1, now)
    covered = [c for c in cov if c["coverage"] is not None]
    overall = (sum(c["coverage"] for c in covered) / len(covered)) if covered else None
    verify = store.verify_ledger()
    lrange = store.ledger_range(t0, t1)
    budget = cfg.alerts.false_alarm_budget

    # ---- PDF ------------------------------------------------------------------
    ink, muted, olive = (0.08, 0.09, 0.08), (0.38, 0.39, 0.36), (0.31, 0.33, 0.25)
    doc = Doc(title=f"FobGuard Monthly Security Report - {title}", author=f"Anankos FobGuard {__version__}")

    def header(d):
        d.text(d.m, d.H - 36, "ANANKOS FOBGUARD  |  MONTHLY SECURITY REPORT", BOLD, 8, muted)
        s = title.upper()
        d.text(d.W - d.m - text_width(s, BOLD, 9), d.H - 36, s, BOLD, 9, ink)
        d.line(d.m, d.H - 42, d.W - d.m, d.H - 42, 0.8, olive)
        d.y = d.H - 58

    def footer(d, n, total):
        d.line(d.m, 40, d.W - d.m, 40, 0.5)
        d.text(d.m, 28, f"{cfg.site.name}  |  Generated {_fmt(now, tz, '%Y-%m-%d %H:%M %Z')} by {who}", REG, 7.5, muted)
        s = f"Page {n} of {total}"
        d.text(d.W - d.m - text_width(s, REG, 7.5), 28, s, REG, 7.5, muted)

    doc.header, doc.footer = header, footer
    doc.pages = []
    doc.new_page()
    doc.text(doc.m, doc.y - 22, "Monthly Security Report", BOLD, 24, ink)
    doc.y -= 34
    doc.text(doc.m, doc.y - 16, title, BOLD, 15, olive)
    doc.y -= 26
    doc.text(doc.m, doc.y - 10, f"{cfg.site.name}  |  {cfg.site.timezone}", REG, 10, muted)
    doc.y -= 24

    doc.heading("1. At a glance")
    doc.kv([
        ("Monitoring coverage", f"{overall * 100:.1f}% average across {len(covered)} sensor(s)" if overall is not None
         else "No coverage data recorded for this month"),
        ("Security incidents", f"{len(real)} (critical {sev['critical']}, high {sev['high']}, medium {sev['medium']})"),
        ("Staff review", f"{verdicts['real']} confirmed real, {verdicts['false_alarm']} false alarm(s), "
                         f"{verdicts['unreviewed']} not reviewed"),
        ("False alarms vs limit", f"{verdicts['false_alarm']} of {budget} allowed"
                                  + (" - OVER LIMIT, thresholds should be reviewed" if verdicts["false_alarm"] > budget else "")),
        ("Time to acknowledge", (f"median {_dur(statistics.median(acks))}, slowest {_dur(max(acks))}, "
                                 f"{sum(1 for a in acks if a <= 300)} of {len(real)} within 5 min") if acks
         else ("no incidents" if not real else "none acknowledged")),
        ("Text / call alerts", f"{len(sent)} sent" + (f", {len(failed)} failed" if failed else "")
                               + (f"; escalated to backup contact {len(escalated)} time(s)" if escalated else "")),
        ("Training drills", f"{len(drills)} held" if drills else "None this month"),
        ("After-hours key activity", f"{len(after)} event(s); {len(crew_sessions)} crew session(s)"),
        ("Log integrity", f"PASSED - {verify['records']} records verified" if verify["ok"]
         else f"FAILED at record {verify['first_bad']}"),
    ], key_w=0.32)

    doc.heading("2. Monitoring coverage")
    doc.para("Each sensor reports every 5 minutes. Coverage is the share of those reports showing the sensor "
             "working; time when FobGuard itself was off counts as not monitored.", REG, 9, muted)
    doc.gap(4)
    doc.table([("Sensor", 0.3), ("Area", 0.28), ("Coverage", 0.14), ("Monitored", 0.13), ("Longest gap", 0.15)],
              [[names.sensor(c["sensor"]), names.zone(c["zone"]),
                f"{c['coverage'] * 100:.1f}%" if c["coverage"] is not None else "no data",
                f"{c['hours']:.0f} h", _dur(c["longest_gap"]) if c["longest_gap"] else "none"] for c in cov], size=8.5)

    doc.heading("3. Security incidents")
    if real:
        vd = {"real": "Real", "false_alarm": "False alarm"}
        doc.table([("Case", 0.12), ("When", 0.13), ("What", 0.27), ("Where", 0.17), ("Response", 0.19), ("Verdict", 0.12)],
                  [[i["case_number"] or str(i["id"]), _fmt(i["opened"], tz), i["title"], names.zones_text(i["zone"] or ""),
                    f"{i['acknowledged_by']} ({_dur(i['acknowledged_at'] - i['opened'])})" if i["acknowledged_at"]
                    else "not acknowledged", vd.get(i["verdict"], "Not reviewed")] for i in real], size=8)
    else:
        doc.para("No security incidents were recorded this month.", REG, 10)

    doc.heading("4. Training drills")
    if drills:
        doc.table([("Case", 0.2), ("When", 0.14), ("Drill", 0.34), ("Run by", 0.14), ("Acknowledged", 0.18)],
                  [[i["case_number"], _fmt(i["opened"], tz), (i["drill"] or {}).get("label", ""), (i["drill"] or {}).get("by", ""),
                    f"{i['acknowledged_by']} ({_dur(i['acknowledged_at'] - i['opened'])})" if i["acknowledged_at"] else "no"]
                   for i in drills], size=8)
    else:
        doc.para("No training drills were held this month. Anankos recommends at least one per quarter.", REG, 10)

    doc.heading("5. After-hours crew sessions")
    if crew_sessions:
        doc.table([("Started", 0.22), ("Crew", 0.3), ("Planned length", 0.18), ("Note", 0.3)],
                  [[_fmt(c["details"].get("start"), tz), c["details"].get("by", ""),
                    _dur(c["details"]["until"] - c["details"].get("start", c["details"]["until"])), c["details"].get("note", "")]
                   for c in crew_sessions], size=8)
    else:
        doc.para("No crew sessions this month.", REG, 10)

    doc.heading("6. Log integrity")
    doc.kv([("Verification", f"PASSED - {verify['records']} records verified" if verify["ok"]
             else f"FAILED at record {verify['first_bad']} - log may have been altered"),
            ("Records this month", f"{lrange['count']}" + (f" (records {lrange['first']} to {lrange['last']})"
                                                           if lrange["count"] else "")),
            ("Chain head", verify["head"])], key_w=0.3, size=9)

    doc.heading("7. About this report")
    doc.para("FobGuard is a passive, receive-only radio monitoring system that watches key-fob radio traffic on the "
             "dealership lot and alerts staff to signal blocking, copied or replayed codes, code scanning and relay "
             "attacks. This report summarises what FobGuard recorded during the month; incident evidence packages "
             "with full timelines and raw radio data are available for every case listed above.", REG, 9.5)
    doc.gap(18)
    for field_name in ("Reviewed by (General Manager):", "Signature:", "Date:"):
        doc.space(28)
        doc.text(doc.m, doc.y - 10, field_name, BOLD, 9.5, ink)
        doc.line(doc.m + 190, doc.y - 12, doc.W - doc.m, doc.y - 12, 0.6, (0.3, 0.3, 0.3))
        doc.y -= 28

    pdf = doc.render()
    out_dir = engine.data_dir / "reports" / "monthly"
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"FobGuard_Monthly_{month}.pdf"
    path.write_bytes(pdf)
    sha = hashlib.sha256(pdf).hexdigest()
    store.log("monthly_report", now, {"month": month, "file": path.name, "sha256": sha, "generated_by": who})
    store.commit()
    return {"month": month, "title": title, "path": str(path), "name": path.name, "sha256": sha, "pdf": pdf}


def previous_month(now: float, tz) -> str:
    d = dt.datetime.fromtimestamp(now, tz).replace(day=1) - dt.timedelta(days=1)
    return d.strftime("%Y-%m")


def auto_generate(engine, now: float) -> str | None:
    """On/after the 1st, save last month's report once (if FobGuard was running then)."""
    if engine.store is None or engine.data_dir is None:
        return None
    tz = engine.cfg.site.tz()
    month = previous_month(now, tz)
    path = Path(engine.data_dir) / "reports" / "monthly" / f"FobGuard_Monthly_{month}.pdf"
    if path.exists():
        return None
    t0, t1, _ = month_bounds(month, tz)
    if not engine.store.heartbeats_between(t0, t1):
        return None
    return build_monthly_report(engine, month, "FobGuard (automatic)")["path"]
