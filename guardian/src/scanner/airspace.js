'use strict';
/*
 * airspace.js - "Wireless Airspace" scanning around THIS device.
 *
 * Two radios that a normal laptop/PC actually has can observe the air around
 * them, with no extra hardware and no admin rights, using built-in OS commands:
 *
 *   1. Bluetooth  - enumerate the Bluetooth devices this machine knows about
 *                   (paired / connected / present) and the adapter's state
 *                   (powered, discoverable). Read-only.
 *   2. Wi-Fi airspace - survey the OTHER Wi-Fi networks/access points nearby
 *                   (not just the one we are joined to). This is the real "RF"
 *                   a Wi-Fi card can see, and it is what lets us spot open
 *                   networks and possible "evil-twin" routers impersonating
 *                   your own network name.
 *
 * HONEST LIMITATION (surfaced to the user as a finding):
 *   Broad-spectrum RF scanning - sub-GHz remotes, Zigbee/Z-Wave, hidden
 *   transmitters/"bugs", drone control links - is physically impossible from a
 *   laptop's Wi-Fi/Bluetooth radios. It requires a Software Defined Radio
 *   (RTL-SDR, HackRF, etc.). We tell the user that plainly and offer an
 *   optional expert hook (rtl_433 / rtl_power) when such hardware is present,
 *   rather than pretending the built-in radios can do it.
 *
 * Everything here only observes and advises. It never pairs, connects, joins,
 * or transmits.
 */
const { run } = require('./netinfo');

/* ------------------------------------------------------------------ *
 * Finding helper (kept local so this module does not import checks.js,
 * which imports us - avoids a require cycle). Same shape as checks.js.
 * ------------------------------------------------------------------ */
function newFinding(f) {
  return Object.assign(
    { id: '', severity: 'info', title: '', device: null, plain: '', why: '', steps: [], routerLink: false },
    f
  );
}

/* Names that are adapters/radios/stacks, not real peripherals. */
const ADAPTER_HINTS = [
  'enumerator', 'radio', 'adapter', 'rfcomm', 'bthport', 'bthmini',
  'microsoft bluetooth', 'bluetooth device (personal area', 'bluetooth le enumerator',
  'generic attribute', 'avrcp', 'bluetooth device (rfcomm', 'hands-free', 'a2dp',
  'controller'
];
function looksLikeAdapter(name) {
  const n = String(name || '').toLowerCase();
  return ADAPTER_HINTS.some((h) => n.includes(h));
}

/* ================================================================== *
 * BLUETOOTH
 * ================================================================== */
async function scanBluetooth() {
  const platform = process.platform;
  const result = {
    available: false,
    powered: null,         // true/false/null(unknown)
    discoverable: null,    // true/false/null(unknown) - "visible" to others
    adapterName: null,
    devices: [],           // [{ name, address, connected, paired }]
    note: null
  };
  try {
    if (platform === 'win32') {
      // Enumerate present Bluetooth PnP devices. Peripherals show up here once
      // they have been paired/seen; raw BLE advertisement scanning needs WinRT
      // which we cannot reach from a plain shell, so we report known devices.
      const ps = [
        '-NoProfile', '-NonInteractive', '-Command',
        "Get-PnpDevice -Class Bluetooth -PresentOnly -ErrorAction SilentlyContinue | " +
        "Select-Object FriendlyName,Status | ForEach-Object { $_.FriendlyName + '|' + $_.Status }"
      ];
      const out = await run('powershell', ps, 12000);
      if (out && out.trim()) {
        result.available = true;
        result.powered = true; // present devices imply the radio is on
        for (const line of out.split(/\r?\n/)) {
          const t = line.trim();
          if (!t || !t.includes('|')) continue;
          const [name, status] = t.split('|');
          const nm = (name || '').trim();
          if (!nm) continue;
          if (looksLikeAdapter(nm)) { if (!result.adapterName) result.adapterName = nm; continue; }
          result.devices.push({
            name: nm,
            address: null,
            connected: /ok/i.test(status || ''),
            paired: true
          });
        }
      }
      // Discoverability is a registry/Settings toggle we do not read; leave null
      // and let the analyzer advise a manual check.
      return dedupeBt(result);
    }

    if (platform === 'darwin') {
      const out = await run('system_profiler', ['SPBluetoothDataType', '-json'], 15000);
      if (out && out.trim()) {
        result.available = true;
        try {
          const j = JSON.parse(out);
          const root = (j.SPBluetoothDataType && j.SPBluetoothDataType[0]) || {};
          const ctrl = root.controller_properties || root.local_device_title || {};
          const state = (ctrl.controller_state || '').toLowerCase();
          if (state) result.powered = state.includes('on') || state.includes('attrib_on');
          const disc = (ctrl.controller_discoverable || '').toLowerCase();
          if (disc) result.discoverable = disc.includes('on');
          const collect = (arr, connected) => {
            for (const entry of arr || []) {
              for (const [name, info] of Object.entries(entry)) {
                const addr = info && (info.device_address || info.device_addr) || null;
                result.devices.push({ name, address: addr, connected, paired: true });
              }
            }
          };
          collect(root.device_connected, true);
          collect(root.device_not_connected, false);
          collect(root.device_paired, false);
        } catch (_) {
          // Fallback to text form if JSON parse fails.
          const txt = await run('system_profiler', ['SPBluetoothDataType'], 15000);
          result.powered = /State:\s*On/i.test(txt) ? true : (/State:\s*Off/i.test(txt) ? false : null);
          result.discoverable = /Discoverable:\s*On/i.test(txt) ? true : (/Discoverable:\s*Off/i.test(txt) ? false : null);
        }
      }
      return dedupeBt(result);
    }

    // Linux (BlueZ)
    const show = await run('bluetoothctl', ['show'], 8000);
    if (show && show.trim()) {
      result.available = true;
      const nm = show.match(/Name:\s*(.+)/i);
      if (nm) result.adapterName = nm[1].trim();
      const pw = show.match(/Powered:\s*(yes|no)/i);
      if (pw) result.powered = /yes/i.test(pw[1]);
      const dc = show.match(/Discoverable:\s*(yes|no)/i);
      if (dc) result.discoverable = /yes/i.test(dc[1]);
    }
    // Paired / known devices.
    const devs = await run('bluetoothctl', ['devices'], 8000);
    if (devs && devs.trim()) {
      result.available = true;
      // Which are currently connected?
      const connOut = await run('bluetoothctl', ['devices', 'Connected'], 8000);
      const connected = new Set(
        (connOut || '').split(/\r?\n/).map((l) => (l.match(/Device\s+([0-9A-F:]{17})/i) || [])[1]).filter(Boolean)
      );
      for (const line of devs.split(/\r?\n/)) {
        const m = line.match(/Device\s+([0-9A-F:]{17})\s+(.+)/i);
        if (!m) continue;
        result.devices.push({
          name: m[2].trim(),
          address: m[1].toUpperCase(),
          connected: connected.has(m[1].toUpperCase()),
          paired: true
        });
      }
    }
    if (!result.available) {
      result.note = 'Bluetooth tools were not available on this system.';
    }
    return dedupeBt(result);
  } catch (_) {
    return result;
  }
}

function dedupeBt(result) {
  const seen = new Set();
  result.devices = result.devices.filter((d) => {
    const key = (d.address || d.name || '').toLowerCase();
    if (!key || seen.has(key)) return false;
    seen.add(key);
    return true;
  });
  return result;
}

/* ================================================================== *
 * WI-FI AIRSPACE (nearby access points)
 * ================================================================== */
function classifyWifiSec(text) {
  const t = (text || '').toLowerCase();
  if (!t || t === 'none' || t === '--') return { level: 'open', label: 'Open (no password)' };
  if (t.includes('wpa3') || t.includes('sae')) return { level: 'wpa3', label: 'WPA3' };
  if (t.includes('wpa2')) return { level: 'wpa2', label: 'WPA2' };
  if (t.includes('wep')) return { level: 'wep', label: 'WEP (broken)' };
  if (t.includes('wpa')) return { level: 'wpa', label: 'WPA (old)' };
  // Anything with no recognized crypto that advertises "open"/"none" is unprotected.
  if (t.includes('open') || t.includes('none')) return { level: 'open', label: 'Open (no password)' };
  return { level: 'unknown', label: text };
}

async function scanWifiAirspace() {
  const platform = process.platform;
  const nets = []; // { ssid, bssid, security:{level,label}, signal(0-100|null), channel }
  try {
    if (platform === 'win32') {
      const out = await run('netsh', ['wlan', 'show', 'networks', 'mode=bssid'], 15000);
      if (out) parseNetshNetworks(out, nets);
    } else if (platform === 'darwin') {
      const airport = '/System/Library/PrivateFrameworks/Apple80211.framework/Versions/Current/Resources/airport';
      const out = await run(airport, ['-s'], 15000);
      if (out) parseAirportScan(out, nets);
    } else {
      // Linux - trigger a rescan then list.
      let out = await run('nmcli', ['-t', '-f', 'SSID,BSSID,SECURITY,SIGNAL,CHAN', 'dev', 'wifi', 'list', '--rescan', 'yes'], 15000);
      if (!out) out = await run('nmcli', ['-t', '-f', 'SSID,BSSID,SECURITY,SIGNAL,CHAN', 'dev', 'wifi'], 12000);
      if (out) parseNmcli(out, nets);
    }
  } catch (_) { /* best effort */ }
  return dedupeNets(nets);
}

function parseNetshNetworks(out, nets) {
  // Blocks start with "SSID 1 : NAME"; each has Authentication + one or more BSSID blocks.
  const blocks = out.split(/\n(?=SSID \d+\s*:)/);
  for (const b of blocks) {
    const ssidM = b.match(/SSID \d+\s*:\s*(.*)/);
    if (!ssidM) continue;
    const ssid = ssidM[1].trim();
    const auth = (b.match(/Authentication\s*:\s*(.+)/i) || [])[1] || '';
    const bssidMatches = [...b.matchAll(/BSSID \d+\s*:\s*([0-9a-f:]{17})/gi)];
    const signalMatches = [...b.matchAll(/Signal\s*:\s*(\d+)%/gi)];
    const chanMatches = [...b.matchAll(/Channel\s*:\s*(\d+)/gi)];
    if (!bssidMatches.length) {
      nets.push({ ssid, bssid: null, security: classifyWifiSec(auth), signal: null, channel: null });
      continue;
    }
    bssidMatches.forEach((m, i) => {
      nets.push({
        ssid,
        bssid: m[1].toUpperCase(),
        security: classifyWifiSec(auth),
        signal: signalMatches[i] ? Number(signalMatches[i][1]) : null,
        channel: chanMatches[i] ? Number(chanMatches[i][1]) : null
      });
    });
  }
}

function parseAirportScan(out, nets) {
  const lines = out.split(/\r?\n/).slice(1); // drop header
  for (const line of lines) {
    if (!line.trim()) continue;
    // SSID may contain spaces; BSSID is a fixed MAC token. Split on the MAC.
    const m = line.match(/^(.*?)\s+([0-9a-f]{2}(?::[0-9a-f]{2}){5})\s+(-?\d+)\s+([\d,+\-]+)\s+.*?\s+(\S.*)$/i);
    if (m) {
      const rssi = Number(m[3]);
      // Map RSSI (~-30 strong .. -90 weak) to a rough 0-100.
      const signal = Math.max(0, Math.min(100, Math.round(2 * (rssi + 100))));
      nets.push({
        ssid: m[1].trim(),
        bssid: m[2].toUpperCase(),
        security: classifyWifiSec(m[5]),
        signal,
        channel: Number((m[4] || '').split(',')[0]) || null
      });
    }
  }
}

function parseNmcli(out, nets) {
  for (const raw of out.split(/\r?\n/)) {
    if (!raw.trim()) continue;
    // nmcli -t escapes ':' inside BSSID as '\:'. Protect those first.
    const line = raw.replace(/\\:/g, '\u0001');
    const parts = line.split(':').map((p) => p.replace(/\u0001/g, ':'));
    const [ssid, bssid, security, signal, chan] = parts;
    nets.push({
      ssid: (ssid || '').trim() || '(hidden network)',
      bssid: bssid ? bssid.toUpperCase() : null,
      security: classifyWifiSec(security),
      signal: signal ? Number(signal) : null,
      channel: chan ? Number(chan) : null
    });
  }
}

function dedupeNets(nets) {
  const seen = new Set();
  const out = [];
  for (const n of nets) {
    const key = (n.bssid || '') + '|' + n.ssid;
    if (seen.has(key)) continue;
    seen.add(key);
    out.push(n);
  }
  // Strongest signal first (nulls last).
  out.sort((a, b) => (b.signal == null ? -1 : b.signal) - (a.signal == null ? -1 : a.signal));
  return out;
}

/* ================================================================== *
 * COLLECT EVERYTHING
 * ================================================================== */
async function scanAirspace(opts = {}) {
  const [bluetooth, wifiNetworks] = await Promise.all([
    opts.bluetooth === false ? Promise.resolve(null) : scanBluetooth(),
    opts.wifi === false ? Promise.resolve([]) : scanWifiAirspace()
  ]);
  return {
    scannedAt: new Date().toISOString(),
    bluetooth,
    wifiNetworks,
    platform: process.platform
  };
}

/* ================================================================== *
 * ANALYZE -> plain-English findings (same shape as checks.js)
 *   airspace: output of scanAirspace()
 *   opts.connectedSsid: the SSID this machine is joined to (from wifi.js) so we
 *                       can spot a look-alike "evil twin" of your own network.
 * ================================================================== */
function analyzeAirspace(airspace, opts = {}) {
  const findings = [];
  if (!airspace) return findings;
  const bt = airspace.bluetooth;
  const nets = airspace.wifiNetworks || [];
  const myssid = (opts.connectedSsid || '').trim();

  // ---------- Bluetooth ----------
  if (bt && bt.available) {
    if (bt.discoverable === true) {
      findings.push(newFinding({
        id: 'bt-discoverable', severity: 'medium',
        title: 'Your Bluetooth is visible to everyone nearby',
        plain: 'This device\u2019s Bluetooth is set to "discoverable", so any phone, laptop, or gadget in range can see it and try to connect.',
        why: 'A discoverable adapter invites pairing attempts and makes you easy to single out and target in public places.',
        steps: [
          'Open your Bluetooth settings.',
          'Turn OFF "discoverable" / "visible to nearby devices" (on Windows it is usually only on while the settings page is open).',
          'Keep Bluetooth itself on for your own gadgets - just not advertising to strangers.'
        ]
      }));
    }

    const connectedDevices = bt.devices.filter((d) => d.connected);
    const pairedDevices = bt.devices;

    if (pairedDevices.length) {
      findings.push(newFinding({
        id: 'bt-paired-review', severity: 'low',
        title: `${pairedDevices.length} Bluetooth device${pairedDevices.length > 1 ? 's are' : ' is'} paired with this computer`,
        plain: `This computer remembers ${pairedDevices.length} Bluetooth device(s): ${pairedDevices.map((d) => d.name).slice(0, 8).join(', ')}${pairedDevices.length > 8 ? '\u2026' : ''}.`,
        why: 'A paired device can reconnect automatically. An old or unrecognized pairing (a borrowed speaker, a previous owner\u2019s accessory, a stranger\u2019s headset) is a quiet way back in.',
        steps: [
          'Open your Bluetooth settings and look at the paired-devices list.',
          'Remove / "forget" anything you do not recognize or no longer use.',
          'Keep only the accessories you actually own and trust.'
        ]
      }));
    } else {
      findings.push(newFinding({
        id: 'bt-hygiene', severity: 'info',
        title: 'Bluetooth is on with no paired devices',
        plain: 'Your Bluetooth radio is available but nothing is paired right now.',
        why: 'Bluetooth is low-risk when nothing is paired, but leaving it on in public still lets nearby devices probe it.',
        steps: [
          'Turn Bluetooth off when you are out and not using any wireless accessories.',
          'Keep your operating system updated so the Bluetooth stack stays patched.'
        ]
      }));
    }

    if (connectedDevices.length) {
      findings.push(newFinding({
        id: 'bt-connected', severity: 'info',
        title: `${connectedDevices.length} Bluetooth device${connectedDevices.length > 1 ? 's' : ''} connected right now`,
        plain: `Currently connected: ${connectedDevices.map((d) => d.name).join(', ')}.`,
        why: 'Just confirming what is actively linked so you can spot anything that should not be.',
        steps: ['If any connected device is not yours, disconnect and "forget" it, then update your other accessories\u2019 firmware.']
      }));
    }
  } else {
    findings.push(newFinding({
      id: 'bt-unavailable', severity: 'info',
      title: 'Bluetooth could not be read on this computer',
      plain: 'Guardian could not reach a Bluetooth adapter (it may be off, absent, or blocked).',
      why: 'No action needed - this is just letting you know the Bluetooth part of the scan had nothing to report.',
      steps: ['If this computer has Bluetooth and you use it, make sure it is turned on, then re-run the scan.']
    }));
  }

  // ---------- Wi-Fi airspace ----------
  if (nets.length) {
    // Evil-twin / rogue AP: same SSID as yours but seen on more than one radio,
    // or an extra copy of your network name using weaker security.
    if (myssid) {
      const sameName = nets.filter((n) => n.ssid && n.ssid.trim() === myssid);
      const uniqueBssids = new Set(sameName.map((n) => n.bssid).filter(Boolean));
      const weakTwin = sameName.find((n) => ['open', 'wep', 'wpa'].includes(n.security.level));
      if (uniqueBssids.size > 1 || weakTwin) {
        findings.push(newFinding({
          id: 'airspace-evil-twin', severity: 'high',
          title: 'A nearby network is impersonating your Wi-Fi name',
          plain: `Guardian sees more than one access point broadcasting "${myssid}"${weakTwin ? ', and one of them uses weaker security' : ''}. That can be a harmless mesh/extender - or an "evil twin" set up to trick your devices into connecting to an attacker.`,
          why: 'If your phone or laptop auto-joins a fake copy of your network, an attacker can read or alter your traffic and capture passwords.',
          steps: [
            'If you use a mesh system or Wi-Fi extenders, this is expected - no action needed.',
            'If you do NOT, treat it as suspicious: this may be someone nearby impersonating your network.',
            'Rename your real Wi-Fi to something unique and give it a strong WPA2/WPA3 password.',
            'On your devices, "forget" the network and reconnect only to your known router, then tell neighbors/building management if it persists.'
          ]
        }));
      }
    }

    const openNearby = nets.filter((n) => n.security.level === 'open' && n.ssid && n.ssid !== '(hidden network)');
    if (openNearby.length) {
      findings.push(newFinding({
        id: 'airspace-open-nearby', severity: 'low',
        title: `${openNearby.length} open Wi-Fi network${openNearby.length > 1 ? 's' : ''} nearby`,
        plain: `There ${openNearby.length > 1 ? 'are' : 'is'} ${openNearby.length} password-free network(s) in range: ${openNearby.map((n) => `"${n.ssid}"`).slice(0, 6).join(', ')}${openNearby.length > 6 ? '\u2026' : ''}.`,
        why: 'Open networks are not yours to fix, but they are a classic lure - "free Wi-Fi" is an easy way to get devices to connect to an attacker.',
        steps: [
          'Do not let your devices auto-join open networks.',
          'On phones/laptops, turn off "ask to join / auto-join open networks".',
          'If you must use public Wi-Fi, use a VPN.'
        ]
      }));
    }

    findings.push(newFinding({
      id: 'airspace-survey', severity: 'info',
      title: `${nets.length} Wi-Fi access point${nets.length > 1 ? 's' : ''} detected in the air around you`,
      plain: `Guardian surveyed the airwaves and found ${nets.length} access point(s) broadcasting nearby.`,
      why: 'This is your wireless neighborhood. Most are neighbors\u2019 networks; the survey is here so you can spot anything that should not be.',
      steps: ['Review the "Wireless Airspace" list and confirm you recognize your own network(s). Everything else is normal background Wi-Fi.']
    }));
  }

  // ---------- Honest RF limitation + expert hook ----------
  findings.push(newFinding({
    id: 'rf-spectrum-note', severity: 'info',
    title: 'Full RF spectrum scanning needs special hardware',
    plain: 'Guardian scans the two radios your computer actually has - Wi-Fi and Bluetooth. It cannot see other wireless signals (sub-GHz remotes, Zigbee/Z-Wave smart-home gear, hidden transmitters or "bugs", drone links). No laptop can, without extra equipment.',
    why: 'Being honest matters: detecting those signals physically requires a Software Defined Radio (an inexpensive RTL-SDR, or a HackRF for a wider range). We will not pretend the built-in radios can do something they cannot.',
    steps: [
      'Day to day, the Wi-Fi + Bluetooth airspace scan covers the signals most home attacks actually use.',
      'For a true RF sweep (e.g. to check for hidden transmitters), get an RTL-SDR (~$30) and run a tool like rtl_433 or a spectrum view (rtl_power / SDR#).',
      'Expert users: Guardian\u2019s Operator Console can be pointed at rtl_433 JSON output if you have the hardware connected.'
    ]
  }));

  return findings;
}

module.exports = {
  scanAirspace,
  scanBluetooth,
  scanWifiAirspace,
  analyzeAirspace,
  classifyWifiSec,
  // Exposed for unit testing of the OS-output parsers.
  _parsers: { parseNetshNetworks, parseAirportScan, parseNmcli, dedupeNets }
};
