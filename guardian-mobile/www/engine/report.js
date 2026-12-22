'use strict';
/* report.js (mobile) - self-contained branded HTML report for Share/Export.
   Browser-global port of desktop src/scanner/report.js (debrief section uses
   GuardianDebrief). Pure function, no I/O. */
(function (global) {
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const SEV = { critical: '#d9534f', high: '#d97c41', medium: '#d9a441', low: '#8fbf5a', info: '#8a8d86' };

  function buildReportHtml(r) {
    const when = new Date(r.generatedAt || Date.now()).toLocaleString();
    const sc = r.score >= 75 ? '#8fbf5a' : r.score >= 45 ? '#d9a441' : '#d9534f';
    const badges = ['critical', 'high', 'medium', 'low', 'info'].filter((s) => r.counts && r.counts[s] > 0)
      .map((s) => '<span class="badge" style="color:' + SEV[s] + ';border-color:' + SEV[s] + '66">' + r.counts[s] + ' ' + s + '</span>').join('');
    const findings = (r.findings || []).map((f) =>
      '<div class="finding" style="border-left-color:' + SEV[f.severity] + '"><div class="fh"><span class="sev" style="background:' + SEV[f.severity] + '22;color:' + SEV[f.severity] + '">' + esc(f.severity) + '</span><span class="ft">' + esc(f.title) + '</span></div><p class="fp">' + esc(f.plain) + '</p>' +
      (f.why ? '<p class="fw"><b>Why it matters:</b> ' + esc(f.why) + '</p>' : '') +
      '<div class="fl">How to fix it</div><ol class="fs">' + (f.steps || []).map((s) => '<li>' + esc(s) + '</li>').join('') + '</ol></div>').join('');
    const devices = (r.devices || []).map((d) => {
      const name = d.isGateway ? 'Your router' : d.isThisDevice ? 'This device' : (d.name || d.vendor || 'Unidentified device');
      const ports = (d.ports || []).length ? d.ports.map((p) => '<span class="pt">' + p.port + ' ' + esc(p.name) + '</span>').join(' ') : '<span class="pt dim">no common ports open</span>';
      return '<tr><td class="mono">' + esc(d.ip) + '</td><td>' + esc(name) + (d.mac ? '<div class="mono dim">' + esc(d.mac) + '</div>' : '') + '</td><td>' + ports + '</td></tr>';
    }).join('');
    let air = '';
    if (r.airspace) {
      const bt = r.airspace.bluetooth, nets = r.airspace.wifiNetworks || [], myssid = (r.wifi && r.wifi.ssid || '').trim();
      const btRows = (bt && bt.available && bt.devices && bt.devices.length)
        ? bt.devices.map((d) => '<tr><td>' + esc(d.name || 'Unknown') + '</td><td class="mono">' + esc(d.address || 'paired') + '</td><td>' + (d.connected ? '<span class="pt">CONNECTED</span>' : 'paired') + '</td></tr>').join('')
        : '<tr><td colspan="3" class="dim">' + (bt && bt.available ? 'No paired Bluetooth devices.' : 'Bluetooth off or not read.') + '</td></tr>';
      const netRows = nets.length ? nets.map((n) => {
        const mine = myssid && n.ssid && n.ssid.trim() === myssid, lvl = n.security ? n.security.level : 'unknown';
        const col = lvl === 'open' ? SEV.critical : (lvl === 'wep' || lvl === 'wpa') ? SEV.medium : SEV.low;
        return '<tr><td>' + esc(n.ssid || '(hidden)') + (mine ? ' <span class="pt">YOUR NETWORK</span>' : '') + '</td><td><span class="pt" style="border-color:' + col + '88;color:' + col + '">' + esc(n.security ? n.security.label : 'unknown') + '</span></td><td class="mono dim">' + (n.signal != null ? n.signal + '% ' : '') + (n.channel != null ? 'ch' + n.channel + ' ' : '') + esc(n.bssid || '') + '</td></tr>';
      }).join('') : '<tr><td colspan="3" class="dim">No nearby Wi-Fi detected.</td></tr>';
      const btState = bt && bt.available ? (bt.powered === false ? 'OFF' : 'ON') : 'not detected';
      air = '<h2>Wireless airspace</h2><p class="note">Bluetooth: <b>' + btState + '</b>' + (bt && bt.discoverable === true ? ' &middot; <b style="color:#d9a441">VISIBLE to nearby devices</b>' : '') + '</p>' +
        '<table><thead><tr><th>Bluetooth device</th><th>Address</th><th>State</th></tr></thead><tbody>' + btRows + '</tbody></table>' +
        '<table style="margin-top:12px"><thead><tr><th>Nearby Wi-Fi</th><th>Security</th><th>Signal / ch / BSSID</th></tr></thead><tbody>' + netRows + '</tbody></table>';
    }
    const debrief = esc(window.GuardianDebrief ? window.GuardianDebrief.buildDebriefPrompt(r) : '');
    return '<!DOCTYPE html><html lang="en"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Anankos Guardian Report</title><style>' +
      ':root{--green:#8fbf5a;--olive:#4e5540;--grey:#6b6e68}*{box-sizing:border-box}body{font-family:system-ui,-apple-system,"Segoe UI",sans-serif;color:#1a1c18;background:#efeee8;margin:0;padding:20px;line-height:1.55}.wrap{max-width:860px;margin:0 auto;background:#fff;border:1px solid #d7d5cc;border-radius:12px;overflow:hidden}.top{background:linear-gradient(140deg,#1b2015,#050605);color:#f5f4ef;padding:22px 24px}.brand{font-size:19px;font-weight:600}.brand span{color:var(--green)}.sub{font-family:ui-monospace,monospace;font-size:10px;letter-spacing:.14em;text-transform:uppercase;color:#b3b5ae;margin-top:3px}.body{padding:22px 24px}.score{font-size:42px;font-weight:300;color:' + sc + '}.score small{font-size:15px;color:var(--grey)}.grade{font-family:ui-monospace,monospace;font-size:11px;letter-spacing:.1em;text-transform:uppercase;color:var(--olive)}.summary{font-size:17px;font-weight:300;margin:4px 0 14px}.badge{display:inline-block;font-family:ui-monospace,monospace;font-size:10px;letter-spacing:.08em;text-transform:uppercase;padding:4px 9px;border:1px solid;border-radius:5px;margin:0 6px 6px 0}h2{font-size:12px;letter-spacing:.12em;text-transform:uppercase;color:var(--olive);border-bottom:1px solid #e2e0d7;padding-bottom:8px;margin:26px 0 14px;font-family:ui-monospace,monospace}.finding{border:1px solid #e2e0d7;border-left-width:4px;border-radius:8px;padding:12px 16px;margin-bottom:10px;background:#fafaf7}.fh{display:flex;align-items:center;gap:10px;margin-bottom:5px}.sev{font-family:ui-monospace,monospace;font-size:9px;letter-spacing:.1em;text-transform:uppercase;padding:3px 8px;border-radius:4px}.ft{font-weight:600;font-size:14px}.fp{color:#33352f;margin:2px 0 7px}.fw{background:#f0f0e8;border-radius:6px;padding:8px 11px;font-size:13px;margin:0 0 9px}.fl{font-family:ui-monospace,monospace;font-size:10px;letter-spacing:.1em;text-transform:uppercase;color:#5a7a32;margin-bottom:4px}.fs{margin:0;padding-left:20px}.fs li{margin:4px 0}table{width:100%;border-collapse:collapse;font-size:13px}th,td{text-align:left;padding:8px 9px;border-bottom:1px solid #e9e7de;vertical-align:top}th{font-family:ui-monospace,monospace;font-size:10px;letter-spacing:.1em;text-transform:uppercase;color:var(--grey)}.mono{font-family:ui-monospace,monospace;font-size:11px}.dim{color:#9a9c93}.pt{display:inline-block;font-family:ui-monospace,monospace;font-size:10px;padding:2px 6px;border:1px solid #ccc;border-radius:4px;margin:1px}.note{font-size:12px;color:#5a5c52}pre{white-space:pre-wrap;word-wrap:break-word;background:#0b0c0a;color:#d7e4c3;font-family:ui-monospace,monospace;font-size:11px;line-height:1.6;padding:16px;border-radius:8px}@media print{body{padding:0;background:#fff}.wrap{border:0}}</style></head><body><div class="wrap"><div class="top"><div class="brand">ANANKOS <span>GUARDIAN</span></div><div class="sub">Home Network Security Report &middot; ' + esc(when) + '</div></div><div class="body"><div class="score">' + r.score + '<small>/100</small></div><div class="grade">Network Health &mdash; ' + esc(r.grade) + '</div><div class="summary">' + esc(summaryLine(r)) + '</div><div>' + badges + '</div><h2>What to fix</h2>' + (findings || '<p>No problems were flagged.</p>') + '<h2>Devices found</h2><table><thead><tr><th>Address</th><th>Device</th><th>Open services</th></tr></thead><tbody>' + devices + '</tbody></table>' + air + '<h2>AI debrief prompt</h2><p class="note">Copy the box below into any AI assistant for a plain-language explanation. It contains your local device addresses &mdash; only paste it somewhere you trust.</p><pre>' + debrief + '</pre></div></div></body></html>';
  }

  function summaryLine(r) {
    const c = r.counts || {}, urgent = (c.critical || 0) + (c.high || 0);
    if (urgent === 0 && (c.medium || 0) === 0) return 'No serious problems found. A few optional tips below.';
    if (urgent === 0) return 'No urgent problems. ' + c.medium + ' thing(s) worth tidying up.';
    return urgent + ' issue(s) need your attention. See the fixes below.';
  }

  global.GuardianReport = { buildReportHtml: buildReportHtml };
})(window);
