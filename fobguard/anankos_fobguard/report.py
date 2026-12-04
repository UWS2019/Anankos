"""Law-enforcement evidence package for one incident.

Produces FobGuard_Case_<YYYYMMDD>.zip containing:

  Case_<n>_Report.pdf     human-readable report incl. chain-of-custody form
  timeline.csv            every event on the incident (detections, texts/calls, acknowledgements)
  raw_rf_frames.csv       every decoded radio frame around the incident, with full symbol data
  ledger.jsonl            the hash-chained log entries for the incident window
  evidence/*.cf32/.json   raw radio recordings (IQ) of the attack signals + metadata
  MANIFEST.txt            SHA-256 of every file above
  README.txt              how to verify the files and replay the recordings
"""

from __future__ import annotations

import csv
import datetime as dt
import hashlib
import io
import json
import time
import zipfile
from pathlib import Path

from . import __version__
from .pdf import BOLD, MONO, REG, Doc

GLOSSARY = {
    "jamming": "Continuous radio energy in the key-fob band that stops car remotes from reaching vehicles.",
    "fob_during_jam": "A genuine key-fob signal sent while the band was being blocked; the car may not have "
                      "received it, and the signal may have been recorded.",
    "replay": "A rolling key-fob code that had already been used was transmitted again. Genuine remotes never "
              "reuse a code, so this indicates a recorded signal being played back.",
    "rollback": "Several previously-used codes played back in their original order (a known technique for "
                "resynchronising and opening some vehicles).",
    "bruteforce": "Many different key-fob codes transmitted far faster than a person can press a remote "
                  "(code scanning).",
    "stored_key_responding": "A key held in key storage transmitted while the site was closed. Stored keys only "
                             "transmit when woken by a vehicle or a relay device.",
    "lf_interrogation": "Low-frequency (125 kHz) wake-up signals of the kind used by keyless-entry systems and "
                        "relay devices.",
    "after_hours_activity": "Key-fob use while the site was closed.",
    "sensor_offline": "A FobGuard sensor stopped delivering data.",
    "receiver_saturation": "A very strong transmitter close to a sensor.",
}
TECH_KINDS = set(GLOSSARY)

LABELS = {
    "jamming": "Signal blocking (jamming)", "jamming_ended": "Signal blocking ended",
    "fob_during_jam": "Key press while blocked", "replay": "Replayed key code", "rollback": "Code replay sequence",
    "bruteforce": "Code scanning", "stored_key_responding": "Stored key transmitting",
    "lf_interrogation": "Key wake-up signal (LF)", "after_hours_activity": "After-hours key use",
    "sensor_offline": "Sensor offline", "receiver_saturation": "Strong transmitter",
    "acknowledged": "Staff acknowledged", "verdict": "Staff verdict", "notification": "Text / call alert",
    "report_generated": "Evidence package released", "crew_mode": "Crew mode", "names_changed": "Settings change",
    "fixed_code_repeat": "Fixed-code device", "antenna_changed": "Antenna changed",
}


def label(kind: str) -> str:
    return LABELS.get(kind, kind.replace("_", " ").capitalize())


class ReportError(ValueError):
    pass


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _fmt(t: float | None, tz, with_date=True) -> str:
    if not t:
        return "-"
    d = dt.datetime.fromtimestamp(t, tz)
    return d.strftime("%Y-%m-%d %H:%M:%S %Z" if with_date else "%H:%M:%S")


def _iso(t: float) -> str:
    return dt.datetime.fromtimestamp(t, dt.timezone.utc).isoformat(timespec="milliseconds")


def build_case_package(engine, incident_id: int, requested_by: str) -> dict:
    store = engine.store
    if store is None or engine.data_dir is None:
        raise ReportError("Reports need the evidence database (run FobGuard with storage enabled)")
    inc = store.get_incident(incident_id)
    if inc is None:
        raise ReportError(f"No incident #{incident_id}")
    tz = engine.cfg.site.tz()
    names = engine.names
    case = inc.get("case_number") or dt.datetime.fromtimestamp(inc["opened"], tz).strftime("%Y%m%d") + f"-{incident_id}"
    dets = store.incident_detections(incident_id)
    for d in dets:
        d["details"] = json.loads(d["details"] or "{}")
    last = max([inc["updated"]] + [d["t"] for d in dets])
    t0, t1 = inc["opened"] - 300, last + 300
    drill = json.loads(inc["drill"]) if inc.get("drill") else None
    inc["drill"] = drill
    # a drill report shows only the drill's simulated sensor; a real report never shows drill traffic
    frames = [p for p in store.packets_between(t0, t1) if (p["monitor"] == "drill") == bool(drill)]
    ledger = store.ledger_window(t0, t1)
    verify = store.verify_ledger()
    generated = time.time()
    who = (requested_by or "staff")[:60]

    # ---- data files ----------------------------------------------------------------
    files: dict[str, bytes] = {}

    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["time_utc", "time_local", "unix_time", "event", "severity", "sensor_id", "sensor_name",
                "zone", "area_name", "description", "details_json"])
    for d in dets:
        w.writerow([_iso(d["t"]), _fmt(d["t"], tz), f"{d['t']:.3f}", d["kind"], d["severity"], d["monitor"],
                    names.sensor(d["monitor"]) if d["monitor"] else "", d["zone"],
                    names.zone(d["zone"]) if d["zone"] else "", d["message"], json.dumps(d["details"], default=str)])
    files["timeline.csv"] = buf.getvalue().encode("utf-8-sig")

    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["time_utc", "time_local", "unix_time", "sensor_id", "sensor_name", "area_name", "freq_mhz",
                "rssi_dbfs", "modulation", "unit_us", "symbols_count", "repeats", "fingerprint", "symbols"])
    for p in frames:
        w.writerow([_iso(p["t"]), _fmt(p["t"], tz), f"{p['t']:.6f}", p["monitor"], names.sensor(p["monitor"]),
                    names.zone(p["zone"]), f"{p['freq_mhz']:.4f}", f"{p['rssi_dbfs']:.1f}", p["modulation"],
                    f"{p['unit_us']:.1f}", p["length"], p["repeats"], p["fingerprint"], p["symbols"]])
    files["raw_rf_frames.csv"] = buf.getvalue().encode("utf-8-sig")

    files["ledger.jsonl"] = "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in ledger).encode("utf-8")

    ev_dir = engine.data_dir / "evidence" / case
    evidence = []
    if ev_dir.is_dir():
        for f in sorted(ev_dir.iterdir()):
            if f.suffix in (".cf32", ".json"):
                data = f.read_bytes()
                files[f"evidence/{f.name}"] = data
                if f.suffix == ".cf32":
                    meta = {}
                    side = f.with_suffix(".json")
                    if side.exists():
                        meta = json.loads(side.read_text(encoding="utf-8"))
                    evidence.append({"file": f"evidence/{f.name}", "bytes": len(data), "sha256": _sha(data),
                                     "meta": meta})

    hashes = {name: _sha(data) for name, data in files.items()}

    # ---- PDF -------------------------------------------------------------------------
    pdf = _render_pdf(engine, inc, case, dets, frames, ledger, verify, evidence, hashes, generated, who, tz)
    pdf_name = f"Case_{case}_Report.pdf"
    files = {pdf_name: pdf, **files}
    hashes = {pdf_name: _sha(pdf), **hashes}

    files["README.txt"] = _readme(case).encode("utf-8")
    hashes["README.txt"] = _sha(files["README.txt"])
    manifest = (f"Anankos FobGuard evidence package - Case {case}\n"
                f"Generated {_fmt(generated, tz)} ({_iso(generated)}) by {who}\n"
                f"Algorithm: SHA-256. Verify with: sha256sum -c MANIFEST.txt  (Windows: Get-FileHash)\n\n"
                + "".join(f"{h}  {n}\n" for n, h in hashes.items()))
    files["MANIFEST.txt"] = manifest.encode("utf-8")

    out_dir = engine.data_dir / "reports"
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = dt.datetime.fromtimestamp(generated, tz).strftime("%Y%m%d-%H%M%S")
    zpath = out_dir / f"FobGuard_Case_{case}_{stamp}.zip"
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(f"Case_{case}/{name}", data)
    zip_sha = _sha(zpath.read_bytes())

    # record the release in the tamper-evident log and on the incident
    record = {"case_number": case, "incident_id": incident_id, "package": zpath.name, "package_sha256": zip_sha,
              "pdf_sha256": hashes[pdf_name], "generated_by": who}
    store.log("report_generated", generated, record)
    mem = engine.correlator.get(incident_id)
    note = f"Evidence package generated by {who}: {zpath.name} (SHA-256 {zip_sha[:16]}...)."
    if mem is not None:
        engine.incident_note(mem, "report_generated", note, record)
    else:
        from .models import Detection, Severity
        store.detection(Detection("report_generated", Severity.INFO, generated, "", inc["zone"], note, record),
                        incident_id)
        store.commit()
    return {"case_number": case, "zip_path": str(zpath), "zip_name": zpath.name, "zip_sha256": zip_sha,
            "pdf": pdf, "pdf_name": pdf_name}


def _readme(case: str) -> str:
    return f"""Anankos FobGuard evidence package - Case {case}

FILES
  Case_{case}_Report.pdf  Human-readable report with timeline and chain-of-custody form.
  timeline.csv            All events recorded for this incident (UTC and local time).
  raw_rf_frames.csv       Every radio frame FobGuard decoded from 5 minutes before to 5 minutes
                          after the incident, including the full pulse-timing symbols.
  ledger.jsonl            Entries from FobGuard's hash-chained event log for the same window.
                          Each entry's "hash" = SHA-256(prev | seq | t | kind | data).
  evidence/*.cf32         Raw radio recordings (complex64 IQ samples) of the attack signals.
  evidence/*.json         Sample rate, centre frequency, time and SHA-256 for each recording.
  MANIFEST.txt            SHA-256 of every file.

VERIFY INTEGRITY
  Linux/macOS:  sha256sum -c MANIFEST.txt
  Windows:      Get-FileHash -Algorithm SHA256 <file>   and compare with MANIFEST.txt

REPLAY A RECORDING
  The .cf32 files open in GNU Radio, Inspectrum or Universal Radio Hacker
  (format: complex float32, sample rate and frequency in the matching .json),
  or with FobGuard itself:  fobguard analyze <file>.cf32 --freq <MHz> --rate <S/s> --format cf32

FobGuard is a passive, receive-only system. It records radio signal data, not personal
information or the content of communications.
"""


def _render_pdf(engine, inc, case, dets, frames, ledger, verify, evidence, hashes, generated, who, tz) -> bytes:
    from .plain import PLAIN
    names = engine.names
    site = engine.cfg.site
    ink = (0.08, 0.09, 0.08)
    muted = (0.38, 0.39, 0.36)
    olive = (0.31, 0.33, 0.25)
    doc = Doc(title=f"FobGuard RF Incident Report - Case {case}", author=f"Anankos FobGuard {__version__}")

    drill = inc.get("drill")

    def header(d: Doc):
        if drill:
            d.rect(0, d.H - 22, d.W, 22, fill=(0.96, 0.77, 0.26))
            d.text(d.m, d.H - 15, "TRAINING DRILL  -  NOT A REAL INCIDENT  -  SIMULATED SIGNALS", BOLD, 9, ink)
        d.text(d.m, d.H - 36, "ANANKOS FOBGUARD  |  " + ("TRAINING DRILL REPORT" if drill else "RF INCIDENT REPORT"),
               BOLD, 8, muted)
        case_label = f"CASE {case}"
        from .pdf import text_width
        d.text(d.W - d.m - text_width(case_label, BOLD, 9), d.H - 36, case_label, BOLD, 9, ink)
        d.line(d.m, d.H - 42, d.W - d.m, d.H - 42, 0.8, olive)
        d.y = d.H - 58

    def footer(d: Doc, n, total):
        d.line(d.m, 40, d.W - d.m, 40, 0.5)
        d.text(d.m, 28, f"Generated {_fmt(generated, tz)} by {who}  |  Verify files against MANIFEST.txt (SHA-256)",
               REG, 7.5, muted)
        from .pdf import text_width
        s = f"Page {n} of {total}"
        d.text(d.W - d.m - text_width(s, REG, 7.5), 28, s, REG, 7.5, muted)

    doc.header, doc.footer = header, footer
    doc.pages = []
    doc.new_page()

    # ---- title block ----------------------------------------------------------------
    doc.text(doc.m, doc.y - 22, "Training Drill Report" if drill else "RF Incident Report", BOLD, 24, ink)
    doc.y -= 34
    doc.text(doc.m, doc.y - 16, f"Case number {case}", BOLD, 15, olive)
    doc.y -= 26
    doc.text(doc.m, doc.y - 10, f"{site.name}  |  All times {site.timezone} unless marked UTC", REG, 10, muted)
    doc.y -= 24

    plain = PLAIN.get(inc["title"], {})
    zones = [z.strip() for z in (inc["zone"] or "").split(",") if z.strip()]
    sensors = sorted({d["monitor"] for d in dets if d["monitor"] and d["kind"] in TECH_KINDS})
    notes = [d for d in dets if d["kind"] == "notification"]
    acks = [d for d in dets if d["kind"] == "acknowledged"]
    duration = max(0.0, inc["updated"] - inc["opened"])
    verdict = {"real": "Real incident", "false_alarm": "False alarm", "drill": "Drill / test"}.get(
        inc.get("verdict") or "", "Not reviewed yet")
    integrity = (f"PASSED - {verify['records']} log records verified" if verify["ok"]
                 else f"FAILED at record {verify['first_bad']} - log may have been altered")

    doc.heading("1. Summary")
    drill_rows = [("TRAINING DRILL", f"{drill.get('label', '')} - run by {drill.get('by', '')}. Simulated signals "
                                     f"on a virtual sensor; real sensors kept monitoring. Texts/calls: "
                                     f"{'on (marked DRILL)' if drill.get('notify') else 'off'}.")] if drill else []
    doc.kv(drill_rows + [
        ("Case number", case),
        ("Site", site.name),
        ("Location", ", ".join(names.zone(z) for z in zones) or "-"),
        ("What happened", (plain.get("headline", inc["title"]) + f" (system classification: {inc['title']})")),
        ("Severity", (inc["severity"] or "").upper()),
        ("First detected", f"{_fmt(inc['opened'], tz)}   ({_iso(inc['opened'])} UTC)"),
        ("Last activity", f"{_fmt(inc['updated'], tz)}   (duration {duration / 60:.1f} min)"),
        ("Sensors involved", ", ".join(names.sensor(s) + ("" if s == "drill" else f" [{s}]") for s in sensors) or "-"),
        ("Staff response", (f"{inc['acknowledged_by']} at {_fmt(inc['acknowledged_at'], tz)}"
                            + (f" ({acks[0]['details'].get('via')})" if acks else "")) if inc.get("acknowledged_by")
         else "Not acknowledged"),
        ("Text / call alerts", f"{sum(1 for n in notes if n['details'].get('ok'))} sent"
                               + (f", {sum(1 for n in notes if not n['details'].get('ok'))} failed"
                                  if any(not n['details'].get('ok') for n in notes) else "")),
        ("Staff verdict", verdict + (f" (by {inc['verdict_by']})" if inc.get("verdict_by") else "")),
        ("Raw radio recordings", f"{len(evidence)} file(s)"),
        ("Log integrity", integrity),
    ])

    doc.heading("2. What the system observed")
    if plain.get("why"):
        doc.para(plain["why"], REG, 10)
        doc.gap(4)
    kinds = [k for k in dict.fromkeys(d["kind"] for d in dets) if k in GLOSSARY]
    for k in kinds:
        n = sum(1 for d in dets if d["kind"] == k)
        doc.para(f"{label(k)} ({n}x): {GLOSSARY[k]}", REG, 9.5, ink)
        doc.gap(2)

    doc.heading("3. Timeline")
    rows = []
    for d in dets:
        where = names.zone(d["zone"]) if d["zone"] else ""
        who_s = names.sensor(d["monitor"]) if d["monitor"] else ""
        rows.append([_fmt(d["t"], tz, with_date=False), label(d["kind"]),
                     " / ".join(x for x in (who_s, where) if x) or "-", d["message"]])
    doc.table([("Time", 0.11), ("Event", 0.17), ("Sensor / area", 0.2), ("Description", 0.52)], rows, size=8)

    doc.heading("4. Raw radio data (decoded key-fob frames)")
    doc.para(f"{len(frames)} radio frames were decoded between {_fmt(frames[0]['t'], tz) if frames else '-'} and "
             f"{_fmt(frames[-1]['t'], tz) if frames else '-'} (incident window +/- 5 minutes). "
             "Full pulse-timing data for every frame is in raw_rf_frames.csv. A fingerprint identifies an exact "
             "code word: the same fingerprint appearing again later indicates a replayed signal.", REG, 9, muted)
    doc.gap(4)
    limit = 150
    rows = [[_fmt(p["t"], tz, with_date=False) + f".{int((p['t'] % 1) * 1000):03d}", names.sensor(p["monitor"]),
             f"{p['freq_mhz']:.3f}", f"{p['rssi_dbfs']:.1f}", p["modulation"].upper(), str(p["length"]),
             p["fingerprint"]] for p in frames[:limit]]
    doc.table([("Time", 0.15), ("Sensor", 0.25), ("MHz", 0.1), ("dBFS", 0.08), ("Mod.", 0.08), ("Symbols", 0.1),
               ("Fingerprint", 0.24)], rows, size=7.5, mono_cols={6})
    if len(frames) > limit:
        doc.para(f"... {len(frames) - limit} more frames in raw_rf_frames.csv", REG, 8, muted)

    doc.heading("5. Raw radio recordings and data files")
    if evidence:
        rows = [[e["file"], f"{e['bytes'] / 1e6:.2f} MB",
                 f"{names.sensor(e['meta'].get('sensor', ''))} - {label(e['meta'].get('detection', ''))}, "
                 f"{e['meta'].get('sample_rate_hz', 0) / 1e6:.3f} MS/s at {e['meta'].get('center_freq_hz', 0) / 1e6:.3f} MHz",
                 e["sha256"]] for e in evidence]
        doc.table([("File", 0.25), ("Size", 0.09), ("Content", 0.3), ("SHA-256", 0.36)], rows, size=7.5, mono_cols={3})
    else:
        doc.para("No raw recordings were captured for this incident.", REG, 9, muted)
    doc.gap(6)
    doc.table([("Data file", 0.3), ("SHA-256", 0.7)],
              [[n, h] for n, h in hashes.items() if not n.startswith("evidence/")], size=7.5, mono_cols={1})

    doc.heading("6. Log integrity")
    seqs = [e["seq"] for e in ledger]
    doc.para("FobGuard writes every radio frame, detection, alert, acknowledgement and configuration change to an "
             "append-only log in which each entry contains the SHA-256 hash of the entry before it. Altering, "
             "inserting or deleting any entry breaks every hash after it.", REG, 9.5)
    doc.gap(4)
    doc.kv([("Verification", integrity),
            ("Chain head (latest)", verify["head"]),
            ("Entries in this window", f"{len(ledger)}" + (f" (records {seqs[0]} to {seqs[-1]})" if seqs else "")),
            ("Software", f"Anankos FobGuard {__version__}")], key_w=0.3, size=9)

    doc.heading("7. Method and limitations")
    doc.para("FobGuard is a passive, receive-only radio monitoring system. It never transmits. It decodes the timing "
             "of key-fob radio signals and flags patterns that do not occur in normal use (blocked signals, re-used "
             "rolling codes, machine-speed code scanning, stored keys transmitting after hours). It records radio "
             "signal data only - no personal data, audio or video. A detection shows that a signal pattern occurred "
             "at a sensor; it does not by itself identify a person or a device. Times come from the FobGuard "
             "computer's clock.", REG, 9.5)

    # ---- chain of custody --------------------------------------------------------------
    doc.new_page()
    doc.text(doc.m, doc.y - 18, "Chain of Custody", BOLD, 18, ink)
    doc.y -= 30
    doc.para(f"Case {case}  |  Evidence: FobGuard evidence package (this report, timeline.csv, raw_rf_frames.csv, "
             f"ledger.jsonl, {len(evidence)} raw radio recording(s), MANIFEST.txt). The package file name and its "
             "SHA-256 are recorded in FobGuard's log at the time of release.", REG, 9.5)
    doc.gap(8)
    rows = [["1", _fmt(generated, tz), f"{who} ({site.name}) via FobGuard", "", "Generated from FobGuard evidence store", ""]]
    rows += [[str(i), "", "", "", "", ""] for i in range(2, 9)]
    widths = [("#", 0.04), ("Date / time", 0.15), ("Released by (name, agency)", 0.21),
              ("Received by (name, agency)", 0.21), ("Purpose / location", 0.19), ("Signature", 0.2)]
    # ruled, tall rows for handwriting
    doc.table(widths, rows, size=8.5, zebra=None, grid=True, min_row_h=46)
    doc.gap(16)
    doc.para("Receiving officer: verify the files against MANIFEST.txt (SHA-256) on receipt and record the result "
             "here:", REG, 9.5)
    doc.gap(14)
    for field_name in ("Hashes verified (yes / no):", "Agency case number:", "Officer name and badge:",
                       "Signature / date:"):
        doc.space(26)
        doc.text(doc.m, doc.y - 10, field_name, BOLD, 9.5, ink)
        doc.line(doc.m + 170, doc.y - 12, doc.W - doc.m, doc.y - 12, 0.6, (0.3, 0.3, 0.3))
        doc.y -= 26
    return doc.render()
