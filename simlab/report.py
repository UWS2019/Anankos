"""Printable CDCI-ST assessment report (standalone HTML, prints to PDF)."""
from __future__ import annotations

import html

SEV_COLOR = {"nominal": "#16a34a", "degraded": "#d97706", "severe": "#ea580c", "catastrophic": "#dc2626"}
ST_COLOR = {"ok": "#16a34a", "degraded": "#d97706", "down": "#dc2626"}


def _e(s):
    return html.escape(str(s))


def _badge(sev):
    return f'<span class="sev" style="background:{SEV_COLOR.get(sev, "#64748b")}">{_e(sev.upper())}</span>'


def render_html(r):
    cur = r["current"]
    ms = "".join(f'<tr><td class="t">T+{m["tick"]:03d}</td><td>{_e(m["label"])}</td></tr>' for m in r["milestones"]) \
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
    recs = "".join(f'<tr><td><b>{_e(x["name"])}</b></td><td>{_e(x["desc"])}</td></tr>' for x in r["recommendations"]) \
        or '<tr><td colspan="2" class="muted">All available safeguards were deployed.</td></tr>'
    s = r["score"]
    return f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<title>CDCI-ST Assessment — {_e(r['town'])}</title><style>
 *{{box-sizing:border-box}} body{{font-family:ui-sans-serif,system-ui,"Segoe UI",Arial,sans-serif;color:#0f172a;margin:0;background:#eef2f7}}
 .page{{max-width:920px;margin:0 auto;background:#fff;padding:46px 54px}}
 header{{border-bottom:3px solid #0f766e;padding-bottom:16px;margin-bottom:24px;display:flex;justify-content:space-between;align-items:flex-end}}
 .brand{{font-size:1.4rem;font-weight:800;letter-spacing:.5px;color:#0f766e}} .brand small{{display:block;color:#64748b;font-weight:500;font-size:.72rem;letter-spacing:0}}
 .meta{{text-align:right;color:#64748b;font-size:.82rem}}
 h2{{font-size:.92rem;text-transform:uppercase;letter-spacing:1px;color:#0f766e;border-bottom:1px solid #e2e8f0;padding-bottom:6px;margin:30px 0 14px}}
 .cards{{display:grid;grid-template-columns:repeat(4,1fr);gap:12px}} .kcard{{border:1px solid #e2e8f0;border-radius:10px;padding:12px 14px}}
 .kcard .k{{font-size:.66rem;text-transform:uppercase;letter-spacing:.6px;color:#64748b}} .kcard .v{{font-size:1.5rem;font-weight:800;margin-top:3px}}
 .sev{{color:#fff;padding:3px 10px;border-radius:999px;font-weight:700;font-size:.8rem}}
 table{{width:100%;border-collapse:collapse;font-size:.86rem}} th{{text-align:left;color:#475569;font-weight:600;border-bottom:2px solid #e2e8f0;padding:7px 8px}}
 td{{border-bottom:1px solid #eef2f7;padding:7px 8px;vertical-align:top}} td.t{{font-variant-numeric:tabular-nums;color:#64748b;white-space:nowrap;width:62px}}
 .mono{{font-family:ui-monospace,Menlo,monospace;color:#be185d;white-space:nowrap}} .muted{{color:#94a3b8}}
 .summary{{font-size:.95rem;line-height:1.55}} ul{{margin:8px 0 0;padding-left:20px}}
 .disclaimer{{margin-top:30px;padding:12px 14px;background:#fff7ed;border:1px solid #fed7aa;border-radius:8px;color:#9a3412;font-size:.78rem}}
 footer{{margin-top:20px;color:#94a3b8;font-size:.74rem;text-align:center}}
 @media print{{body{{background:#fff}}.page{{padding:0;max-width:none}}@page{{margin:16mm}}}}
</style></head><body><div class="page">
 <header><div class="brand">CDCI-ST<small>Civilian Defense Critical Infrastructure-Support Team · Assessment</small></div>
   <div class="meta">Town: <b>{_e(r['town'])}</b><br>Generated {_e(r['generated_at'])}<br>Run length: {r['duration_min']} min</div></header>

 <h2>Executive Summary</h2>
 <div class="cards">
   <div class="kcard"><div class="k">Worst severity</div><div class="v">{_badge(r['worst_severity'])}</div></div>
   <div class="kcard"><div class="k">Peak lives at risk</div><div class="v" style="color:#dc2626">{r['peak_lives_at_risk']}</div></div>
   <div class="kcard"><div class="k">Attack events</div><div class="v">{r['action_count']}</div></div>
   <div class="kcard"><div class="k">Prevented</div><div class="v" style="color:#16a34a">{s['blocked']}</div></div>
 </div>
 <p class="summary" style="margin-top:16px">Over this {r['duration_min']}-minute run against {_e(r['town'])}, the modeled
 physical attacks drove town status to <b>{_e(r['worst_severity'].upper())}</b>, with a peak of <b>{r['peak_lives_at_risk']}</b>
 lives at risk. At report time: grid <b>{'up' if cur['grid_ok'] else 'DOWN'}</b>, public water
 <b>{'flowing' if cur['water_ok'] else 'LOST'}</b>, ~{cur['pop_no_power_pct']}% without power and ~{cur['pop_no_water_pct']}%
 without water, airport <b>{_e(cur['airport_status'].upper())}</b>. Safeguards deployed: {deployed}.</p>
 <b style="font-size:.86rem">Active impacts at report time:</b><ul>{notes}</ul>

 <h2>Critical Service-Loss Timeline</h2>
 <table><thead><tr><th>Time</th><th>Milestone</th></tr></thead><tbody>{ms}</tbody></table>

 <h2>Attack Narrative</h2>
 <table><thead><tr><th>Time</th><th>Event</th><th>Effect</th></tr></thead><tbody>{acts}</tbody></table>

 <h2>Facility Status</h2>
 <table><thead><tr><th>Facility</th><th>Status</th><th>Restoration</th></tr></thead><tbody>{facs}</tbody></table>

 <h2>Recommended Safeguards</h2>
 <p class="summary">Physical protections not deployed during this run that would have prevented or blunted the modeled events:</p>
 <table><thead><tr><th>Safeguard</th><th>What it does</th></tr></thead><tbody>{recs}</tbody></table>

 <div class="disclaimer"><b>Simulation notice.</b> Produced by the CDCI-ST Simulation Lab for training and resilience
 assessment. All facilities, events and consequences are modeled; no real infrastructure was accessed.</div>
 <footer>CDCI-ST Simulation Lab · {_e(r['generated_at'])}</footer>
</div></body></html>"""
