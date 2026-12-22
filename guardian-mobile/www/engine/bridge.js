'use strict';
/*
 * bridge.js (mobile) - defines window.guardian, the exact same API the UI
 * (renderer.js) already expects. On a real device it drives the native
 * GuardianScanner Capacitor plugin; in a plain browser it falls back to demo
 * data so the UI can be previewed without a build.
 *
 * This is the mobile equivalent of the desktop preload.js + main.js + the scan
 * orchestrator - but the heavy radio/socket work happens in native Kotlin and
 * the pure analysis stays in GuardianRules (engine/rules.js).
 */
(function () {
  const Cap = window.Capacitor || {};
  const isNative = !!(Cap.isNativePlatform && Cap.isNativePlatform());
  const Plugins = Cap.Plugins || {};
  const Scanner = Plugins.GuardianScanner || null;
  const Clipboard = Plugins.Clipboard || null;
  const Share = Plugins.Share || null;
  const Browser = Plugins.Browser || null;
  const Filesystem = Plugins.Filesystem || null;

  // ---- progress fan-out ----
  const progressListeners = [];
  function emit(evt) { progressListeners.forEach((cb) => { try { cb(evt); } catch (_) {} }); }

  // ---- tiny persistence (phase 1: localStorage; swap for Capacitor Preferences later) ----
  const store = {
    get(k, def) { try { const v = localStorage.getItem(k); return v == null ? def : JSON.parse(v); } catch (_) { return def; } },
    set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch (_) {} }
  };

  const classify = () => window.GuardianRules.classifyWifiSec;

  // Schedule prefs the UI shows (interval/mode/ports) — the native worker keeps
  // its own enabled/lastRun state; these are just for reflecting the form.
  function loadSchedPrefs() {
    return store.get('guardian_sched', { intervalMinutes: 60, mode: 'simple', portSpec: null, lastRunAt: null });
  }
  function saveSchedPrefs(p) {
    const cur = loadSchedPrefs();
    store.set('guardian_sched', Object.assign(cur, p || {}));
  }

  // ---------------------------------------------------------------- scan
  async function runFullScan(opts) {
    opts = opts || {};
    emit({ type: 'phase', phase: 'netinfo', message: 'Detecting your network…' });
    const net = await Scanner.getNetworkInfo();
    const netInfo = { ok: true, cidr: net.cidr, gateway: net.gateway, localIp: net.localIp, prefix: net.prefix };
    emit({ type: 'netinfo', netInfo });

    emit({ type: 'phase', phase: 'discovery', message: 'Looking for devices on ' + net.cidr + '…' });
    const ports = opts.mode === 'expert' && opts.portSpec ? parsePortSpec(opts.portSpec) : window.GuardianRules.DEFAULT_PORTS;
    let subHandle = null;
    if (Scanner.addListener) {
      subHandle = await Scanner.addListener('sweepProgress', (p) => {
        emit({ type: 'progress', phase: p.phase || 'discovery', done: p.done, total: p.total, current: p.current });
      });
    }
    // Run the subnet sweep and the mDNS name discovery at the same time.
    const [swept, mdns] = await Promise.all([
      Scanner.sweep({ ports: ports, timeoutMs: opts.timeout || 800, concurrency: opts.concurrency || 48 }),
      Scanner.mdnsScan ? Scanner.mdnsScan({ durationMs: opts.mdnsMs || 5000 }).catch(() => ({ services: [] })) : Promise.resolve({ services: [] })
    ]);
    if (subHandle && subHandle.remove) { try { await subHandle.remove(); } catch (_) {} }

    // Map IP -> friendly name recovered from mDNS/Bonjour.
    const nameByIp = {};
    (mdns.services || []).forEach((s) => { if (s.ip && s.name) nameByIp[s.ip] = s.name; });

    const devices = (swept.devices || []).map((d) => ({
      ip: d.ip, mac: d.mac || null, vendor: d.vendor || null, name: nameByIp[d.ip] || null,
      isGateway: d.ip === net.gateway, isThisDevice: d.ip === net.localIp,
      ports: window.GuardianRules.enrichPorts(d.openPorts || [])
    }));
    emit({ type: 'devices', count: devices.length, devices });

    emit({ type: 'phase', phase: 'wifi', message: 'Checking your Wi-Fi security…' });
    let wifi = null;
    try { const w = await Scanner.wifiCurrent(); if (w && (w.ssid || w.security)) wifi = { ssid: w.ssid, security: classify()(w.security) }; } catch (_) {}
    emit({ type: 'wifi', wifi });

    emit({ type: 'phase', phase: 'airspace', message: 'Scanning the wireless airspace…' });
    const airspace = await collectAirspace(opts.airspaceMs || 6000);
    emit({ type: 'airspace', airspace });

    emit({ type: 'phase', phase: 'analyze', message: 'Reviewing results…' });
    const analysis = window.GuardianRules.analyze({ netInfo, devices, wifi, airspace });
    const report = Object.assign({ ok: true, generatedAt: new Date().toISOString(), netInfo, wifi, airspace, devices }, analysis);
    emit({ type: 'done', report });
    saveHistory(report, opts.trigger || 'manual');
    return report;
  }

  async function collectAirspace(durationMs) {
    const out = { scannedAt: new Date().toISOString(), platform: window.guardian.platform, bluetooth: null, wifiNetworks: [] };
    try {
      const ble = await Scanner.bleScan({ durationMs: durationMs });
      out.bluetooth = {
        available: !!ble.available, powered: ble.powered, discoverable: ble.discoverable,
        devices: (ble.devices || []).map((d) => ({ name: d.name || 'Unknown device', address: d.address || null, connected: !!d.connected, paired: d.paired !== false }))
      };
    } catch (_) { out.bluetooth = { available: false, devices: [] }; }
    try {
      const w = await Scanner.wifiScan();
      out.wifiNetworks = (w.networks || []).map((n) => ({ ssid: n.ssid, bssid: n.bssid ? String(n.bssid).toUpperCase() : null, security: classify()(n.security), signal: n.signal != null ? n.signal : null, channel: n.channel != null ? n.channel : null }));
    } catch (_) {}
    return out;
  }

  function parsePortSpec(spec) {
    const out = {};
    String(spec).split(',').forEach((part) => {
      part = part.trim();
      const m = part.match(/^(\d+)-(\d+)$/);
      if (m) { for (let p = +m[1]; p <= +m[2] && p <= 65535; p++) out[p] = 1; }
      else if (/^\d+$/.test(part)) out[+part] = 1;
    });
    return Object.keys(out).map(Number);
  }

  // ---------------------------------------------------------------- history
  function saveHistory(report, trigger) {
    const list = store.get('guardian_history', []);
    list.push({ at: report.generatedAt, trigger: trigger, score: report.score, grade: report.grade, counts: report.counts, deviceCount: (report.devices || []).length });
    while (list.length > 500) list.shift();
    store.set('guardian_history', list);
    store.set('guardian_last_report', report);
  }

  // ---------------------------------------------------------------- MOCK (browser preview)
  function mockReport() {
    const airspace = {
      scannedAt: new Date().toISOString(), platform: 'web',
      bluetooth: { available: true, powered: true, discoverable: true, devices: [
        { name: 'Pixel Buds', address: 'AC:BB:CC:00:11:22', connected: true, paired: true },
        { name: 'Unknown-7A3F', address: '77:3F:AA:BB:CC:DD', connected: false, paired: true } ] },
      wifiNetworks: [
        { ssid: 'Dreno_Home', bssid: '34:2C:C4:11:22:33', security: { level: 'wpa3', label: 'WPA3' }, signal: 92, channel: 36 },
        { ssid: 'Dreno_Home', bssid: 'AA:BB:CC:DD:EE:00', security: { level: 'open', label: 'Open (no password)' }, signal: 40, channel: 1 },
        { ssid: 'xfinitywifi', bssid: '3c:36:e4:33:44:55', security: { level: 'open', label: 'Open (no password)' }, signal: 47, channel: 6 } ] };
    const devices = [
      { ip: '192.168.1.1', mac: null, vendor: 'ASUS', isGateway: true, isThisDevice: false, ports: window.GuardianRules.enrichPorts([80]) },
      { ip: '192.168.1.50', mac: null, vendor: 'Google', isGateway: false, isThisDevice: true, ports: [] },
      { ip: '192.168.1.44', mac: null, vendor: 'Hikvision', isGateway: false, isThisDevice: false, ports: window.GuardianRules.enrichPorts([554, 80]) },
      { ip: '192.168.1.77', mac: null, vendor: null, isGateway: false, isThisDevice: false, ports: window.GuardianRules.enrichPorts([23]) } ];
    const wifi = { ssid: 'Dreno_Home', security: { level: 'wpa3', label: 'WPA3' } };
    const netInfo = { ok: true, cidr: '192.168.1.0/24', gateway: '192.168.1.1', localIp: '192.168.1.50' };
    const analysis = window.GuardianRules.analyze({ netInfo, devices, wifi, airspace });
    return Object.assign({ ok: true, generatedAt: new Date().toISOString(), netInfo, wifi, airspace, devices }, analysis);
  }
  async function mockScan() {
    const phases = [['netinfo', 'Detecting your network…'], ['discovery', 'Looking for devices…'], ['ports', 'Checking services…'], ['wifi', 'Checking your Wi-Fi…'], ['airspace', 'Scanning the airspace…'], ['analyze', 'Reviewing results…']];
    for (const [phase, message] of phases) { emit({ type: 'phase', phase, message }); await sleep(260); }
    const report = mockReport(); emit({ type: 'done', report }); saveHistory(report, 'manual'); return report;
  }
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  // ---------------------------------------------------------------- public API
  window.guardian = {
    platform: isNative ? (Cap.getPlatform ? Cap.getPlatform() : 'android') : 'web',
    isNative: isNative,

    // ---- permissions (mobile onboarding) ----
    checkPermissions: async () => {
      if (!(isNative && Scanner && Scanner.checkPermissions)) return { granted: true, states: {} };
      try {
        const s = await Scanner.checkPermissions();
        const vals = Object.values(s || {});
        const granted = vals.length > 0 && vals.every((v) => v === 'granted');
        return { granted: granted, states: s || {} };
      } catch (e) { return { granted: false, states: {}, error: String(e && e.message || e) }; }
    },
    requestPermissions: async () => {
      if (!(isNative && Scanner && Scanner.requestPermissions)) return { granted: true, states: {} };
      try {
        const s = await Scanner.requestPermissions();
        const vals = Object.values(s || {});
        const granted = vals.length > 0 && vals.every((v) => v === 'granted');
        return { granted: granted, states: s || {} };
      } catch (e) { return { granted: false, states: {}, error: String(e && e.message || e) }; }
    },

    getNetworkInfo: async () => {
      if (isNative && Scanner) { try { const n = await Scanner.getNetworkInfo(); return { ok: true, cidr: n.cidr, gateway: n.gateway, localIp: n.localIp }; } catch (e) { return { ok: false, error: String(e && e.message || e) }; } }
      return { ok: true, cidr: '192.168.1.0/24', gateway: '192.168.1.1', localIp: '192.168.1.50' };
    },

    startScan: async (opts) => {
      try { return (isNative && Scanner) ? await runFullScan(opts || {}) : await mockScan(); }
      catch (e) { return { ok: false, error: String(e && e.message || e) }; }
    },

    scanAirspace: async () => {
      try {
        if (isNative && Scanner) {
          let wifi = null;
          try { const w = await Scanner.wifiCurrent(); if (w && (w.ssid || w.security)) wifi = { ssid: w.ssid, security: classify()(w.security) }; } catch (_) {}
          const airspace = await collectAirspace(7000);
          const analysis = window.GuardianRules.analyze({ netInfo: {}, devices: [], wifi, airspace });
          const report = Object.assign({ ok: true, generatedAt: new Date().toISOString(), scope: 'airspace', wifi, airspace, devices: [] }, analysis);
          saveHistory(report, 'airspace');
          return report;
        }
        const m = mockReport(); m.scope = 'airspace'; m.devices = []; return m;
      } catch (e) { return { ok: false, error: String(e && e.message || e) }; }
    },

    onProgress: (cb) => { progressListeners.push(cb); return () => { const i = progressListeners.indexOf(cb); if (i >= 0) progressListeners.splice(i, 1); }; },

    openExternal: async (url) => { if (Browser) { try { await Browser.open({ url }); return true; } catch (_) {} } window.open(url, '_blank'); return true; },

    buildDebrief: async (report) => window.GuardianDebrief.buildDebriefPrompt(report),

    copyText: async (text) => { if (Clipboard) { try { await Clipboard.write({ string: String(text || '') }); return true; } catch (_) {} } try { await navigator.clipboard.writeText(String(text || '')); } catch (_) {} return true; },

    exportReport: async (report, format) => {
      try {
        if (format === 'json') return await shareText(JSON.stringify(report, null, 2), 'anankos-guardian.json', 'application/json');
        if (format === 'html') return await shareText(window.GuardianReport ? window.GuardianReport.buildReportHtml(report) : '<pre>' + escapeHtml(JSON.stringify(report, null, 2)) + '</pre>', 'anankos-guardian.html', 'text/html');
        if (format === 'pdf') return { error: 'On mobile, export as HTML and use your browser/printer to save as PDF.' };
      } catch (e) { return { error: String(e && e.message || e) }; }
      return false;
    },

    // History (localStorage-backed)
    historyLoad: async () => store.get('guardian_history', []),
    historyClear: async () => { store.set('guardian_history', []); return {}; },
    historyExport: async () => { const rows = store.get('guardian_history', []); return await shareText(historyToCsv(rows), 'anankos-guardian-history.csv', 'text/csv'); },
    lastReport: async () => store.get('guardian_last_report', null),

    // AI settings + direct send (fetch to the user's own endpoint)
    aiSettingsLoad: async () => { const s = store.get('guardian_ai', { provider: 'openai', baseUrl: '', model: '', apiKey: '' }); return Object.assign({}, s, { apiKey: s.apiKey ? '********' : '' }); },
    aiSettingsSave: async (cfg) => { const prev = store.get('guardian_ai', {}); const merged = Object.assign({}, prev, cfg || {}); if (!cfg || !cfg.apiKey) merged.apiKey = prev.apiKey; store.set('guardian_ai', merged); return {}; },
    aiSend: async (report, prompt) => { return { error: 'Direct AI send is coming to mobile soon. For now, use "Copy prompt" and paste it into your AI app.' }; },

    // ---- background scheduled re-scans (Android WorkManager) ----
    scheduleStatus: async () => {
      const local = loadSchedPrefs();
      if (isNative && Scanner && Scanner.scheduleStatus) {
        try {
          const s = await Scanner.scheduleStatus();
          return { enabled: !!s.enabled, scanning: false, intervalMinutes: s.intervalMinutes || local.intervalMinutes,
                   mode: local.mode, portSpec: local.portSpec, lastRunAt: s.lastRunAt || local.lastRunAt || null, unsupported: false };
        } catch (_) {}
      }
      return { enabled: false, scanning: false, unsupported: true };
    },
    scheduleStart: async (cfg) => {
      cfg = cfg || {};
      saveSchedPrefs({ intervalMinutes: cfg.intervalMinutes, mode: cfg.mode, portSpec: cfg.portSpec });
      if (isNative && Scanner && Scanner.scheduleStart) {
        try {
          const s = await Scanner.scheduleStart({ intervalMinutes: cfg.intervalMinutes || 60, runOnStart: !!cfg.runOnStart });
          return { enabled: !!s.enabled, scanning: false, intervalMinutes: s.intervalMinutes || cfg.intervalMinutes, mode: cfg.mode, portSpec: cfg.portSpec };
        } catch (e) { return { enabled: false, error: String(e && e.message || e) }; }
      }
      return { enabled: false, unsupported: true };
    },
    scheduleStop: async () => {
      if (isNative && Scanner && Scanner.scheduleStop) { try { await Scanner.scheduleStop(); } catch (_) {} }
      return { enabled: false };
    },
    scheduleRunNow: async () => {
      if (isNative && Scanner && Scanner.scheduleRunNow) {
        try { await Scanner.scheduleRunNow(); } catch (_) {}
        const local = loadSchedPrefs();
        return { enabled: true, scanning: false, intervalMinutes: local.intervalMinutes, mode: local.mode };
      }
      return { enabled: false };
    },
    onScheduleEvent: () => () => {},
    hardenStatus: async () => ({ actions: [], unsupported: true }),
    hardenApply: async () => ({ ok: false, message: 'Device hardening is a desktop-only feature.' }),
    liveStats: async () => null
  };

  async function shareText(text, filename, mime) {
    if (isNative && Filesystem && Share) {
      try {
        const res = await Filesystem.writeFile({ path: filename, data: text, directory: 'CACHE', encoding: 'utf8' });
        await Share.share({ title: 'Anankos Guardian', url: res.uri });
        return filename;
      } catch (_) {}
    }
    try {
      const blob = new Blob([text], { type: mime });
      const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = filename; a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 2000);
      return filename;
    } catch (e) { return { error: String(e && e.message || e) }; }
  }
  function historyToCsv(rows) {
    const head = 'when,trigger,score,grade,critical,high,medium,low,devices';
    const body = (rows || []).map((e) => { const c = e.counts || {}; return [e.at, e.trigger, e.score, e.grade, c.critical || 0, c.high || 0, c.medium || 0, c.low || 0, e.deviceCount || 0].join(','); });
    return [head].concat(body).join('\n');
  }
  function escapeHtml(s) { return String(s).replace(/[&<>]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;' }[c])); }

  // Tag the body so mobile-only CSS applies and desktop-only controls hide.
  try { if (isNative) document.body.classList.add('is-mobile'); } catch (_) {}
})();
