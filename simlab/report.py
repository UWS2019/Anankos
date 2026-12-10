"""Branded CDCI-ST assessment report (standalone HTML, prints cleanly to PDF).

Reads the engine's report dict, including engagement metadata (r['meta']) and an
embedded defended-vs-undefended comparison (r['comparison'], may be None).
"""
from __future__ import annotations

import html
import re

SEV_COLOR = {"nominal": "#16a34a", "degraded": "#d97706", "severe": "#ea580c", "catastrophic": "#dc2626"}
ST_COLOR = {"ok": "#16a34a", "degraded": "#d97706", "down": "#dc2626"}
PRIO_COLOR = {"High": "#dc2626", "Medium": "#d97706", "Low": "#64748b"}

_HEX_COLOR = re.compile(r"^#[0-9A-Fa-f]{3,8}$")


def _e(s):
    return html.escape(str(s))


def _color(c, default="#0f766e"):
    """Only ever emit a validated hex color — the accent is interpolated raw into
    <style>/SVG attributes, so anything else would be an injection vector."""
    c = (c or "").strip()
    return c if _HEX_COLOR.match(c) else default


def _sev_badge(sev):
    return f'<span class="sev" style="background:{SEV_COLOR.get(sev, "#64748b")}">{_e(sev.upper())}</span>'


def _restore(m):
    return f'&gt;{m["restore_cap"]} min' if m.get("restore_capped") else f'{m["restore_min"]} min'


def _money(n, cur="$"):
    a = abs(n)
    sign = "−" if n < 0 else ""
    if a >= 1e6:
        return f"{sign}{cur}{a/1e6:.2f}M"
    if a >= 1e3:
        return f"{sign}{cur}{round(a/1e3)}k"
    return f"{sign}{cur}{round(a)}"


def _logo(accent):
    return (f'<svg width="38" height="38" viewBox="0 0 38 38" fill="none" aria-hidden="true">'
            f'<rect x="1" y="1" width="36" height="36" rx="9" fill="{accent}" fill-opacity="0.1" '
            f'stroke="{accent}" stroke-opacity="0.5"/>'
            f'<circle cx="19" cy="19" r="8" stroke="{accent}" stroke-width="1.8"/>'
            f'<line x1="19" y1="6" x2="19" y2="32" stroke="{accent}" stroke-width="1.6"/>'
            f'<line x1="6" y1="19" x2="32" y2="19" stroke="{accent}" stroke-width="1.6"/></svg>')


def _comparison_section(c, accent):
    if not c:
        return ""
    u, d, dl = c["undefended"], c["defended"], c["deltas"]
    modeled = " · ".join(_e(s["name"]) for s in c["safeguards_modeled"]) or "resilience baseline"

    def row(label, uv, dv, uc="", dc=""):
        return (f'<tr><td class="ck">{label}</td>'
                f'<td class="cu" style="{uc}">{uv}</td>'
                f'<td class="cd" style="{dc}">{dv}</td></tr>')

    bad, good = "color:#dc2626;font-weight:700", "color:#16a34a;font-weight:700"
    rows = (
        row("Worst-case severity", _sev_badge(u["worst_severity"]), _sev_badge(d["worst_severity"]))
        + row("Peak lives at risk", u["peak_lives_at_risk"], d["peak_lives_at_risk"],
              bad if u["peak_lives_at_risk"] else "", good if not d["peak_lives_at_risk"] else "")
        + row("Town without power (peak)", f'{u["peak_pop_no_power_pct"]}%', f'{d["peak_pop_no_power_pct"]}%',
              bad if u["peak_pop_no_power_pct"] else "", good if not d["peak_pop_no_power_pct"] else "")
        + row("Town without water (peak)", f'{u["peak_pop_no_water_pct"]}%', f'{d["peak_pop_no_water_pct"]}%',
              bad if u["peak_pop_no_water_pct"] else "", good if not d["peak_pop_no_water_pct"] else "")
        + row("Facility outage", f'{u["outage_facility_min"]/60:.1f} facility-hrs',
              f'{d["outage_facility_min"]/60:.1f} facility-hrs')
        + row("Time to full restoration", _restore(u), _restore(d))
        + row("Attacks landed",
              f'{u["score"].get("hit",0)+u["score"].get("mitigated",0)} / {u["score"].get("attempts",0)}',
              f'{d["score"].get("hit",0)+d["score"].get("mitigated",0)} / {d["score"].get("attempts",0)}')
    )

    def chip(v, k):
        return f'<div class="roi"><div class="rv">{v}</div><div class="rk">{k}</div></div>'

    chips = (chip(dl["lives_avoided"], "lives taken off risk")
             + chip(f'{dl["pop_power_pts"]} pts', "less of town blacked out")
             + chip(f'{dl["pop_water_pts"]} pts', "less of town without water")
             + chip(f'{dl["outage_min_avoided"]/60:.1f}', "facility-hrs of outage avoided")
             + chip(f'{dl["restore_faster_min"]} min', "faster to full restoration")
             + chip(f'{dl["attacks_stopped"]}/{dl["attacks_total"]}', "attacks blocked or blunted"))

    return f"""
 <h2>Safeguard Impact — Defended vs. Undefended</h2>
 <p class="summary">The same scenario modeled with no protections, then under the recommended
 posture ({modeled}). This quantifies the return on the remediation below.</p>
 <table class="cmp"><thead><tr><th>Metric</th><th class="cu">Undefended</th>
   <th class="cd">Defended — recommended posture</th></tr></thead><tbody>{rows}</tbody></table>
 <div class="roi-title" style="color:{accent}">What the recommended posture prevents</div>
 <div class="roi-grid">{chips}</div>
 {_economics_section(c.get("economics"), accent)}"""


def _economics_section(ec, accent):
    if not ec:
        return ""
    cur = ec.get("currency", "$")
    ratio = f'{ec["benefit_cost_ratio"]}×' if ec.get("benefit_cost_ratio") is not None else "—"
    net = ec["net_benefit"]
    net_color = "#16a34a" if net >= 0 else "#dc2626"

    def big(v, k, color=None):
        style = f'color:{color}' if color else f'color:{accent}'
        return f'<div class="roi"><div class="rv" style="{style}">{v}</div><div class="rk">{k}</div></div>'

    bigs = (big(_money(ec["avoided_loss"], cur), "avoided loss")
            + big(_money(net, cur), "net benefit", net_color)
            + big(ratio, "benefit : cost"))
    return f"""
 <div class="roi-title" style="color:{accent};margin-top:18px">Consequence Economics
   <span style="color:#94a3b8;font-weight:400;text-transform:none;letter-spacing:0">· modeled for a population of {ec["population"]:,}</span></div>
 <table style="margin-bottom:12px"><tbody>
   <tr><td class="ck" style="font-weight:600">Undefended loss</td><td style="text-align:right;color:#dc2626;font-weight:700">{_money(ec["undefended_loss"]["total"], cur)}</td></tr>
   <tr><td class="ck" style="font-weight:600">Defended loss</td><td style="text-align:right;color:#16a34a;font-weight:700">{_money(ec["defended_loss"]["total"], cur)}</td></tr>
   <tr><td class="ck" style="font-weight:600">Safeguard investment (capex)</td><td style="text-align:right;font-weight:700">{_money(ec["investment"], cur)}</td></tr>
 </tbody></table>
 <div class="roi-grid">{bigs}</div>
 <p class="summary" style="font-size:.76rem;color:#94a3b8;margin-top:8px">Modeled estimate. Population-hours without
 power/water and facility-outage-hours are monetized; lives at risk are reported above and never priced.</p>"""


def render_html(r):
    m = r.get("meta", {})
    accent = _color(m.get("accent"))
    firm = m.get("firm") or "CDCI-ST"
    firm_full = m.get("firm_full") or "Civilian Defense Critical Infrastructure-Support Team"
    client = m.get("client") or ""
    site = m.get("site") or r["town"]
    prepared_by = m.get("prepared_by") or ""
    engagement = m.get("engagement") or ""
    classification = m.get("classification") or "CONFIDENTIAL — FOR CLIENT USE"
    cur = r["current"]

    meta_rows = [("Client", client), ("Site / town", site), ("Engagement", engagement),
                 ("Prepared by", prepared_by), ("Date", r["generated_at"])]
    meta_html = "".join(f'<div class="mrow"><span class="mk">{_e(k)}</span>'
                        f'<span class="mv">{_e(v)}</span></div>' for k, v in meta_rows if v)

    ms = "".join(f'<tr><td class="t">T+{x["tick"]:03d}</td><td>{_e(x["label"])}</td></tr>' for x in r["milestones"]) \
        or '<tr><td colspan="2" class="muted">No critical service-loss milestones.</td></tr>'
    acts = "".join(f'<tr><td class="t">T+{a["tick"]:03d}</td><td class="mono">{_e(a["tag"])}</td><td>{_e(a["message"])}</td></tr>'
                   for a in r["actions"]) or '<tr><td colspan="3" class="muted">No attacker actions recorded.</td></tr>'
    facs = "".join(
        f'<tr><td><b>{_e(f["name"])}</b><div class="muted">{_e(f["kind"])}</div></td>'
        f'<td style="color:{ST_COLOR.get(f["status"], "#64748b")};font-weight:700">{_e(f["status"].upper())}</td>'
        f'<td>{("~" + str(int(f["repair_min"])) + " min to restore") if f["repair_min"] else "—"}</td></tr>'
        for f in r["facilities"])
    notes = "".join(f"<li>{_e(n)}</li>" for n in cur["notes"]) or "<li class='muted'>No active impacts at report time.</li>"
    deployed = ", ".join(_e(s) for s in r["safeguards_deployed"]) or '<span class="muted">none</span>'
    recs = "".join(
        f'<tr><td><span class="prio" style="background:{PRIO_COLOR.get(x["priority"], "#64748b")}">{_e(x["priority"])}</span></td>'
        f'<td><b>{_e(x["name"])}</b></td><td>{_e(x.get("action", ""))}</td>'
        f'<td class="muted">{_e(x["desc"])}</td></tr>'
        for x in r["recommendations"]) \
        or '<tr><td colspan="4" class="muted">All available safeguards were deployed.</td></tr>'
    s = r["score"]

    c = r.get("comparison")
    bottom_line = ""
    if c:
        dl = c["deltas"]
        bottom_line = (f'<div class="callout" style="border-color:{accent}">'
                       f'<b>Bottom line.</b> The recommended safeguard posture moves worst-case severity from '
                       f'{_sev_badge(dl["sev_from"])} to {_sev_badge(dl["sev_to"])} — taking <b>{dl["lives_avoided"]}</b> '
                       f'lives off risk, keeping <b>{dl["pop_power_pts"]} points</b> more of the town powered, and restoring '
                       f'service <b>{dl["restore_faster_min"]} minutes</b> sooner.</div>')

    return f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<title>{_e(firm)} Assessment — {_e(site)}</title><style>
 *{{box-sizing:border-box}}
 body{{font-family:ui-sans-serif,system-ui,"Segoe UI",Arial,sans-serif;color:#0f172a;margin:0;background:#eef2f7;font-size:15px}}
 .page{{max-width:940px;margin:0 auto;background:#fff;padding:0 54px 46px}}
 .classbar{{background:{accent};color:#fff;text-align:center;font-size:.66rem;font-weight:700;
   letter-spacing:2px;text-transform:uppercase;padding:6px;margin:0 -54px 0}}
 header{{border-bottom:3px solid {accent};padding:26px 0 18px;margin-bottom:8px;
   display:flex;justify-content:space-between;align-items:flex-start;gap:24px}}
 .brandwrap{{display:flex;gap:13px;align-items:center}}
 .brand{{font-size:1.5rem;font-weight:800;letter-spacing:1px;color:{accent};line-height:1.1}}
 .brand small{{display:block;color:#64748b;font-weight:500;font-size:.68rem;letter-spacing:.3px;margin-top:3px;text-transform:uppercase}}
 .meta{{font-size:.8rem;min-width:260px}}
 .mrow{{display:flex;justify-content:space-between;gap:16px;padding:3px 0;border-bottom:1px solid #f1f5f9}}
 .mk{{color:#94a3b8;text-transform:uppercase;letter-spacing:.4px;font-size:.66rem;font-weight:600}}
 .mv{{font-weight:600;text-align:right}}
 .doctitle{{font-size:1.15rem;font-weight:800;margin:14px 0 4px}}
 h2{{font-size:.86rem;text-transform:uppercase;letter-spacing:1px;color:{accent};
   border-bottom:1px solid #e2e8f0;padding-bottom:6px;margin:30px 0 14px}}
 .cards{{display:grid;grid-template-columns:repeat(4,1fr);gap:12px}}
 .kcard{{border:1px solid #e2e8f0;border-radius:10px;padding:12px 14px;background:#fafbfc}}
 .kcard .k{{font-size:.64rem;text-transform:uppercase;letter-spacing:.6px;color:#64748b}}
 .kcard .v{{font-size:1.5rem;font-weight:800;margin-top:3px}}
 .sev{{color:#fff;padding:3px 10px;border-radius:999px;font-weight:700;font-size:.78rem;white-space:nowrap}}
 table{{width:100%;border-collapse:collapse;font-size:.85rem}}
 th{{text-align:left;color:#475569;font-weight:600;border-bottom:2px solid #e2e8f0;padding:7px 8px}}
 td{{border-bottom:1px solid #eef2f7;padding:7px 8px;vertical-align:top}}
 td.t{{font-variant-numeric:tabular-nums;color:#64748b;white-space:nowrap;width:62px}}
 .mono{{font-family:ui-monospace,Menlo,monospace;color:#be185d;white-space:nowrap}} .muted{{color:#94a3b8}}
 .summary{{font-size:.92rem;line-height:1.55}} ul{{margin:8px 0 0;padding-left:20px}}
 .callout{{margin:16px 0 4px;padding:13px 16px;background:#f0fdfa;border-left:4px solid {accent};
   border-radius:8px;font-size:.9rem;line-height:1.5}}
 table.cmp th.cu,table.cmp td.cu{{background:#fef2f2}} table.cmp th.cd,table.cmp td.cd{{background:#f0fdf6}}
 table.cmp td.ck{{color:#475569;font-weight:600}} table.cmp td{{text-align:center}} table.cmp td.ck{{text-align:left}}
 table.cmp th{{text-align:center}} table.cmp th:first-child{{text-align:left}}
 .roi-title{{font-size:.7rem;text-transform:uppercase;letter-spacing:1.2px;font-weight:700;margin:16px 0 8px}}
 .roi-grid{{display:grid;grid-template-columns:repeat(3,1fr);gap:10px}}
 .roi{{border:1px solid #d1fae5;background:#f0fdf6;border-radius:9px;padding:11px;text-align:center}}
 .roi .rv{{font-size:1.35rem;font-weight:800;color:{accent};font-variant-numeric:tabular-nums}}
 .roi .rk{{font-size:.68rem;color:#475569;margin-top:2px;line-height:1.3}}
 .prio{{color:#fff;font-size:.64rem;font-weight:700;padding:2px 9px;border-radius:999px;letter-spacing:.5px}}
 .disclaimer{{margin-top:30px;padding:12px 14px;background:#fff7ed;border:1px solid #fed7aa;border-radius:8px;color:#9a3412;font-size:.76rem}}
 footer{{margin-top:18px;color:#94a3b8;font-size:.72rem;text-align:center;border-top:1px solid #eef2f7;padding-top:12px}}
 @media print{{body{{background:#fff}}.page{{padding:0;max-width:none}}@page{{margin:14mm}}
   .classbar{{margin:0}}h2{{page-break-after:avoid}}table,.roi-grid,.cards{{page-break-inside:avoid}}}}
</style></head><body><div class="page">
 <div class="classbar">{_e(classification)}</div>
 <header>
   <div class="brandwrap">{_logo(accent)}
     <div class="brand">{_e(firm)}<small>{_e(firm_full)}</small></div></div>
   <div class="meta">{meta_html}</div>
 </header>
 <div class="doctitle">Critical Infrastructure Consequence Assessment</div>

 <h2>Executive Summary</h2>
 <div class="cards">
   <div class="kcard"><div class="k">Worst severity</div><div class="v">{_sev_badge(r['worst_severity'])}</div></div>
   <div class="kcard"><div class="k">Peak lives at risk</div><div class="v" style="color:#dc2626">{r['peak_lives_at_risk']}</div></div>
   <div class="kcard"><div class="k">Attack events</div><div class="v">{r['action_count']}</div></div>
   <div class="kcard"><div class="k">Attacks prevented</div><div class="v" style="color:#16a34a">{s['blocked']}</div></div>
 </div>
 <p class="summary" style="margin-top:16px">Against <b>{_e(site)}</b>, the modeled physical attacks drove town
 status to <b>{_e(r['worst_severity'].upper())}</b>, peaking at <b>{r['peak_lives_at_risk']}</b> lives at risk.
 At report time: grid <b>{'up' if cur['grid_ok'] else 'DOWN'}</b>, public water
 <b>{'flowing' if cur['water_ok'] else 'LOST'}</b>, ~{cur['pop_no_power_pct']}% without power and ~{cur['pop_no_water_pct']}%
 without water, airport <b>{_e(cur['airport_status'].upper())}</b>. Safeguards deployed during the run: {deployed}.</p>
 {bottom_line}
 <b style="font-size:.84rem">Active impacts at report time:</b><ul>{notes}</ul>
 {_comparison_section(c, accent)}

 <h2>Critical Service-Loss Timeline</h2>
 <table><thead><tr><th>Time</th><th>Milestone</th></tr></thead><tbody>{ms}</tbody></table>

 <h2>Attack Narrative</h2>
 <table><thead><tr><th>Time</th><th>Event</th><th>Effect</th></tr></thead><tbody>{acts}</tbody></table>

 <h2>Facility Status</h2>
 <table><thead><tr><th>Facility</th><th>Status</th><th>Restoration</th></tr></thead><tbody>{facs}</tbody></table>

 <h2>Prioritized Remediation</h2>
 <p class="summary">Physical protections not deployed during this run, ranked by impact against the modeled threat:</p>
 <table><thead><tr><th>Priority</th><th>Safeguard</th><th>Action</th><th>What it does</th></tr></thead><tbody>{recs}</tbody></table>

 <div class="disclaimer"><b>Simulation notice.</b> Produced by the {_e(firm)} Simulation Lab for training and resilience
 assessment. All facilities, events and consequences are modeled; no real infrastructure was accessed.</div>
 <footer>{_e(firm)} Simulation Lab · {_e(site)} · {_e(r['generated_at'])}</footer>
</div></body></html>"""
