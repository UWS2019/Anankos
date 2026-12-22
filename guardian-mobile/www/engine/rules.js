'use strict';
/*
 * rules.js (mobile) - the "brain", ported to a plain browser global so it runs
 * inside the Capacitor WebView with no Node/bundler. This is a faithful port of
 * the desktop src/scanner/checks.js + the analysis half of airspace.js.
 *
 * Exposes: window.GuardianRules.analyze(result) -> { findings, score, grade, counts, routerUrl }
 *          window.GuardianRules.PORT_CATALOG, enrichPorts()
 * Pure logic only. It never scans or touches a radio - the native plugin does
 * that and hands the raw data here.
 */
(function (global) {
  const SEVERITY_WEIGHT = { critical: 30, high: 18, medium: 9, low: 3, info: 0 };

  // Curated port catalog (port -> name, risk, note). Mirrors desktop ports.js.
  const PORT_CATALOG = {
    21: { name: 'ftp', risk: 'medium', note: 'unencrypted file transfer' },
    22: { name: 'ssh', risk: 'low', note: 'secure remote login' },
    23: { name: 'telnet', risk: 'high', note: 'plaintext remote control' },
    25: { name: 'smtp', risk: 'low', note: 'mail' },
    53: { name: 'dns', risk: 'low', note: 'name resolution' },
    80: { name: 'http', risk: 'medium', note: 'unencrypted web/admin' },
    110: { name: 'pop3', risk: 'low', note: 'mail' },
    139: { name: 'netbios', risk: 'medium', note: 'windows file sharing' },
    143: { name: 'imap', risk: 'low', note: 'mail' },
    443: { name: 'https', risk: 'low', note: 'encrypted web' },
    445: { name: 'smb', risk: 'medium', note: 'windows file sharing' },
    554: { name: 'rtsp', risk: 'high', note: 'camera video stream' },
    1883: { name: 'mqtt', risk: 'medium', note: 'IoT messaging' },
    1900: { name: 'upnp', risk: 'low', note: 'auto-configuration' },
    2323: { name: 'telnet-alt', risk: 'high', note: 'plaintext remote control' },
    3306: { name: 'mysql', risk: 'high', note: 'database' },
    3389: { name: 'rdp', risk: 'high', note: 'remote desktop' },
    5000: { name: 'upnp-alt', risk: 'low', note: 'auto-configuration' },
    5432: { name: 'postgres', risk: 'high', note: 'database' },
    5555: { name: 'adb', risk: 'high', note: 'android debug bridge' },
    5900: { name: 'vnc', risk: 'high', note: 'remote screen control' },
    5901: { name: 'vnc-1', risk: 'high', note: 'remote screen control' },
    6379: { name: 'redis', risk: 'high', note: 'database' },
    7547: { name: 'tr-069', risk: 'low', note: 'ISP remote management' },
    8001: { name: 'tv-remote', risk: 'low', note: 'smart-tv control' },
    8080: { name: 'http-alt', risk: 'medium', note: 'unencrypted web/admin' },
    8443: { name: 'https-alt', risk: 'low', note: 'encrypted web' },
    27017: { name: 'mongodb', risk: 'high', note: 'database' },
    49152: { name: 'upnp-dyn', risk: 'low', note: 'auto-configuration' }
  };

  // Turn a device's open port numbers into {port,name,risk,note} objects.
  function enrichPorts(portNums) {
    return (portNums || []).map((p) => {
      const c = PORT_CATALOG[p] || { name: 'open', risk: 'low', note: '' };
      return { port: p, name: c.name, risk: c.risk, note: c.note };
    });
  }

  function newFinding(f) {
    return Object.assign(
      { id: '', severity: 'info', title: '', device: null, plain: '', why: '', steps: [], routerLink: false },
      f
    );
  }

  function deviceLabel(d) {
    if (d.isGateway) return 'Your router';
    if (d.isThisDevice) return 'This device';
    if (d.name) return d.name;
    if (d.vendor) return d.vendor + ' device';
    return 'An unidentified device';
  }

  function classifyWifiSec(text) {
    const t = (text || '').toLowerCase();
    if (!t || t === 'none' || t === '--') return { level: 'open', label: 'Open (no password)' };
    if (t.includes('wpa3') || t.includes('sae')) return { level: 'wpa3', label: 'WPA3' };
    if (t.includes('wpa2')) return { level: 'wpa2', label: 'WPA2' };
    if (t.includes('wep')) return { level: 'wep', label: 'WEP (broken)' };
    if (t.includes('wpa')) return { level: 'wpa', label: 'WPA (old)' };
    if (t.includes('open') || t.includes('none')) return { level: 'open', label: 'Open (no password)' };
    return { level: 'unknown', label: text };
  }

  // ---- Wireless airspace analysis (Bluetooth + nearby Wi-Fi) ----
  function analyzeAirspace(airspace, opts) {
    opts = opts || {};
    const findings = [];
    if (!airspace) return findings;
    const bt = airspace.bluetooth;
    const nets = airspace.wifiNetworks || [];
    const myssid = (opts.connectedSsid || '').trim();

    if (bt && bt.available) {
      if (bt.discoverable === true) {
        findings.push(newFinding({
          id: 'bt-discoverable', severity: 'medium',
          title: 'Your Bluetooth is visible to everyone nearby',
          plain: 'This device\u2019s Bluetooth is set to "discoverable", so any phone, laptop, or gadget in range can see it and try to connect.',
          why: 'A discoverable adapter invites pairing attempts and makes you easy to single out and target in public places.',
          steps: ['Open your Bluetooth settings.', 'Turn OFF "discoverable" / "visible to nearby devices".', 'Keep Bluetooth on for your own gadgets - just not advertising to strangers.']
        }));
      }
      const connected = bt.devices.filter((d) => d.connected);
      if (bt.devices.length) {
        findings.push(newFinding({
          id: 'bt-paired-review', severity: 'low',
          title: bt.devices.length + ' Bluetooth device' + (bt.devices.length > 1 ? 's are' : ' is') + ' paired with this device',
          plain: 'This device remembers ' + bt.devices.length + ' Bluetooth device(s): ' + bt.devices.map((d) => d.name).slice(0, 8).join(', ') + (bt.devices.length > 8 ? '\u2026' : '') + '.',
          why: 'A paired device can reconnect automatically. An old or unrecognized pairing is a quiet way back in.',
          steps: ['Open Bluetooth settings and look at the paired-devices list.', 'Remove / "forget" anything you do not recognize or no longer use.', 'Keep only the accessories you actually own and trust.']
        }));
      } else {
        findings.push(newFinding({
          id: 'bt-hygiene', severity: 'info',
          title: 'Bluetooth is on with no paired devices',
          plain: 'Your Bluetooth radio is available but nothing is paired right now.',
          why: 'Bluetooth is low-risk when nothing is paired, but leaving it on in public still lets nearby devices probe it.',
          steps: ['Turn Bluetooth off when you are out and not using any wireless accessories.', 'Keep your operating system updated so the Bluetooth stack stays patched.']
        }));
      }
      if (connected.length) {
        findings.push(newFinding({
          id: 'bt-connected', severity: 'info',
          title: connected.length + ' Bluetooth device' + (connected.length > 1 ? 's' : '') + ' connected right now',
          plain: 'Currently connected: ' + connected.map((d) => d.name).join(', ') + '.',
          why: 'Just confirming what is actively linked so you can spot anything that should not be.',
          steps: ['If any connected device is not yours, disconnect and "forget" it, then update your other accessories\u2019 firmware.']
        }));
      }
    } else {
      findings.push(newFinding({
        id: 'bt-unavailable', severity: 'info',
        title: 'Bluetooth could not be read on this device',
        plain: 'Guardian could not reach a Bluetooth adapter (it may be off, or permission was declined).',
        why: 'No action needed - this is just letting you know the Bluetooth part of the scan had nothing to report.',
        steps: ['If this device has Bluetooth and you use it, make sure it is on and the permission is granted, then re-run the scan.']
      }));
    }

    if (nets.length) {
      if (myssid) {
        const sameName = nets.filter((n) => n.ssid && n.ssid.trim() === myssid);
        const uniqueBssids = {};
        sameName.forEach((n) => { if (n.bssid) uniqueBssids[n.bssid] = 1; });
        const weakTwin = sameName.find((n) => ['open', 'wep', 'wpa'].indexOf(n.security.level) !== -1);
        if (Object.keys(uniqueBssids).length > 1 || weakTwin) {
          findings.push(newFinding({
            id: 'airspace-evil-twin', severity: 'high',
            title: 'A nearby network is impersonating your Wi-Fi name',
            plain: 'Guardian sees more than one access point broadcasting "' + myssid + '"' + (weakTwin ? ', and one of them uses weaker security' : '') + '. That can be a harmless mesh/extender - or an "evil twin" set up to trick your devices into connecting to an attacker.',
            why: 'If your phone or laptop auto-joins a fake copy of your network, an attacker can read or alter your traffic and capture passwords.',
            steps: ['If you use a mesh system or Wi-Fi extenders, this is expected - no action needed.', 'If you do NOT, treat it as suspicious.', 'Rename your real Wi-Fi to something unique and give it a strong WPA2/WPA3 password.', 'On your devices, "forget" the network and reconnect only to your known router.']
          }));
        }
      }
      const openNearby = nets.filter((n) => n.security.level === 'open' && n.ssid && n.ssid !== '(hidden network)');
      if (openNearby.length) {
        findings.push(newFinding({
          id: 'airspace-open-nearby', severity: 'low',
          title: openNearby.length + ' open Wi-Fi network' + (openNearby.length > 1 ? 's' : '') + ' nearby',
          plain: 'There ' + (openNearby.length > 1 ? 'are' : 'is') + ' ' + openNearby.length + ' password-free network(s) in range: ' + openNearby.map((n) => '"' + n.ssid + '"').slice(0, 6).join(', ') + (openNearby.length > 6 ? '\u2026' : '') + '.',
          why: 'Open networks are not yours to fix, but they are a classic lure - "free Wi-Fi" is an easy way to get devices to connect to an attacker.',
          steps: ['Do not let your devices auto-join open networks.', 'Turn off "ask to join / auto-join open networks".', 'If you must use public Wi-Fi, use a VPN.']
        }));
      }
      findings.push(newFinding({
        id: 'airspace-survey', severity: 'info',
        title: nets.length + ' Wi-Fi access point' + (nets.length > 1 ? 's' : '') + ' detected in the air around you',
        plain: 'Guardian surveyed the airwaves and found ' + nets.length + ' access point(s) broadcasting nearby.',
        why: 'This is your wireless neighborhood. Most are neighbors\u2019 networks; the survey is here so you can spot anything that should not be.',
        steps: ['Review the "Wireless Airspace" list and confirm you recognize your own network(s). Everything else is normal background Wi-Fi.']
      }));
    }

    findings.push(newFinding({
      id: 'rf-spectrum-note', severity: 'info',
      title: 'Full RF spectrum scanning needs special hardware',
      plain: 'Guardian scans the two radios your phone actually has - Wi-Fi and Bluetooth. It cannot see other wireless signals (sub-GHz remotes, Zigbee/Z-Wave smart-home gear, hidden transmitters, drone links). No phone can, without extra equipment.',
      why: 'Being honest matters: detecting those signals physically requires a Software Defined Radio (an inexpensive RTL-SDR, or a HackRF for a wider range).',
      steps: ['Day to day, the Wi-Fi + Bluetooth airspace scan covers the signals most home attacks actually use.', 'For a true RF sweep, an RTL-SDR (~$30) with an OTG cable plus an app like RTL-SDR driver + rtl_433 can go further.']
    }));

    return findings;
  }

  // ---- Main analysis ----
  function analyze(result) {
    const findings = [];
    const devices = result.devices || [];
    const wifi = result.wifi;
    const netInfo = result.netInfo || {};
    const gatewayIp = netInfo.gateway;
    const routerUrl = gatewayIp ? 'http://' + gatewayIp : null;

    if (wifi && wifi.security) {
      const lvl = wifi.security.level;
      if (lvl === 'open') {
        findings.push(newFinding({ id: 'wifi-open', severity: 'critical', title: 'Your Wi-Fi has no password',
          plain: 'The network "' + (wifi.ssid || 'your Wi-Fi') + '" is open, so anyone nearby can join it without a password and see your devices.',
          why: 'An open network lets strangers use your internet and attempt to reach your personal devices.',
          steps: ['Open your router settings (type the router address into a web browser).', 'Sign in with the router admin password.', 'Find "Wireless" / "Wi-Fi" settings.', 'Set Security to "WPA3" (or "WPA2").', 'Choose a strong password of at least 12 characters and save.'], routerLink: true }));
      } else if (lvl === 'wep' || lvl === 'wpa') {
        findings.push(newFinding({ id: 'wifi-weak', severity: 'high', title: 'Your Wi-Fi uses outdated security (' + wifi.security.label + ')',
          plain: 'The network "' + (wifi.ssid || 'your Wi-Fi') + '" uses ' + wifi.security.label + ', which can be broken quickly with free tools.',
          why: 'Old Wi-Fi encryption can be cracked, letting an attacker read your traffic or join your network.',
          steps: ['Open your router settings.', 'Go to "Wireless" / "Wi-Fi" security settings.', 'Change the security mode to "WPA3" or "WPA2 (AES)".', 'Save and reconnect your devices.'], routerLink: true }));
      } else if (lvl === 'wpa2') {
        findings.push(newFinding({ id: 'wifi-wpa2', severity: 'info', title: 'Wi-Fi security is acceptable (WPA2)',
          plain: 'Your Wi-Fi uses WPA2, which is fine. If your router supports WPA3, switching to it is even safer.',
          why: 'WPA2 is still secure for home use; WPA3 adds extra protection against password guessing.',
          steps: ['Optional: in router Wi-Fi settings, switch the mode to "WPA3" or "WPA2/WPA3" if available.'], routerLink: true }));
      }
    }

    for (let i = 0; i < devices.length; i++) {
      const d = devices[i];
      const label = deviceLabel(d);
      const ports = d.ports || [];
      const has = {};
      ports.forEach((p) => { has[p.port] = 1; });

      if (has[23] || has[2323]) findings.push(newFinding({ id: 'telnet-' + d.ip, severity: 'high', device: d.ip, title: label + ' allows Telnet remote control', plain: label + ' (' + d.ip + ') has Telnet open. Telnet sends everything, including passwords, as readable text.', why: 'Telnet is a classic target for attackers and malware (this is how many IoT botnets spread).', steps: ['In that device\u2019s settings, find "Remote management", "Telnet", or "Administration".', 'Turn Telnet OFF.', 'If you need remote access, use SSH instead with a strong password.'] }));
      if (has[21]) findings.push(newFinding({ id: 'ftp-' + d.ip, severity: 'medium', device: d.ip, title: label + ' shares files over unencrypted FTP', plain: label + ' (' + d.ip + ') has an FTP server open. FTP logins and files travel unencrypted.', why: 'Anyone on the network can capture FTP credentials.', steps: ['Decide whether you actually use FTP on this device.', 'If not, disable the FTP service.', 'If you need file sharing, prefer SFTP/SMB with a password.'] }));
      if (has[3389]) findings.push(newFinding({ id: 'rdp-' + d.ip, severity: 'high', device: d.ip, title: label + ' has Remote Desktop open', plain: label + ' (' + d.ip + ') accepts Windows Remote Desktop connections.', why: 'Remote Desktop is heavily targeted and can lead to full takeover and ransomware.', steps: ['If unused, turn it off (Windows Settings > System > Remote Desktop > Off).', 'If used, use a long password and enable Network Level Authentication.', 'Make sure your router does NOT forward port 3389.'] }));
      if (has[5900] || has[5901]) findings.push(newFinding({ id: 'vnc-' + d.ip, severity: 'high', device: d.ip, title: label + ' allows remote screen control (VNC)', plain: label + ' (' + d.ip + ') runs VNC, which lets someone see and control its screen remotely.', why: 'VNC is often left without a password or with a weak one.', steps: ['If you did not set up VNC on purpose, disable it.', 'If you need it, set a strong password and restrict it to trusted devices.'] }));
      if (has[5555]) findings.push(newFinding({ id: 'adb-' + d.ip, severity: 'high', device: d.ip, title: label + ' exposes Android Debug Bridge', plain: label + ' (' + d.ip + ') has ADB (port 5555) open, which can allow full remote control of an Android device.', why: 'Open ADB is a well-known way malware spreads between Android/IoT devices.', steps: ['On the device, go to Developer Options and turn OFF "USB/Wireless debugging".', 'If this is a TV box/IoT device, update its firmware and disable debugging.'] }));
      const dbPorts = [3306, 5432, 6379, 27017].filter((p) => has[p]);
      if (dbPorts.length) findings.push(newFinding({ id: 'db-' + d.ip, severity: 'high', device: d.ip, title: label + ' exposes a database to the network', plain: label + ' (' + d.ip + ') has a database service reachable from the network.', why: 'Databases on these ports are frequently left without a password and are a direct route to your data.', steps: ['Confirm this device is meant to run a database.', 'Restrict the database to listen only on localhost if other machines do not need it.', 'Set a strong database password and enable authentication.'] }));
      if (has[554]) findings.push(newFinding({ id: 'cam-' + d.ip, severity: 'medium', device: d.ip, title: label + ' looks like a camera with an open video stream', plain: label + ' (' + d.ip + ') exposes an RTSP video stream (port 554).', why: 'Many cameras ship with default passwords. An open stream can let strangers watch the feed.', steps: ['Log into the camera and change the default username and password.', 'Update the camera firmware.', 'Disable any "cloud"/"P2P" feature you do not use.'] }));
      if (has[1900] || has[5000] || has[49152]) findings.push(newFinding({ id: 'upnp-' + d.ip, severity: 'low', device: d.ip, title: label + ' uses UPnP auto-configuration', plain: label + ' (' + d.ip + ') responds to UPnP, which lets devices open ports and discover each other automatically.', why: 'UPnP is convenient but can let a compromised device silently open your network to the internet.', steps: ['If you do not knowingly need it, consider turning UPnP OFF on the router.', 'Open your router settings and look under "UPnP" / "NAT Forwarding".'], routerLink: d.isGateway }));
      if (has[445] || has[139]) findings.push(newFinding({ id: 'smb-' + d.ip, severity: 'medium', device: d.ip, title: label + ' has Windows file sharing open', plain: label + ' (' + d.ip + ') exposes SMB/NetBIOS file sharing.', why: 'If shares are unprotected or the device is old, it can leak files or spread malware.', steps: ['Make sure the device is fully updated.', 'Share only the folders you intend to, and require a password.', 'Disable SMBv1 if it is still on.'] }));
    }

    const gateway = devices.find((d) => d.isGateway);
    if (gateway) {
      const gp = {};
      (gateway.ports || []).forEach((p) => { gp[p.port] = 1; });
      if ((gp[80] || gp[8080]) && !gp[443]) findings.push(newFinding({ id: 'router-admin-http', severity: 'medium', device: gateway.ip, title: 'Router admin page is unencrypted', plain: 'Your router\u2019s settings page (' + gateway.ip + ') is served over plain HTTP.', why: 'Anyone on your network could capture the router admin password as you log in.', steps: ['Open the router settings.', 'Enable "HTTPS" for the admin page if available.', 'Make sure the admin password is NOT the default one.'], routerLink: true }));
      findings.push(newFinding({ id: 'router-admin-password', severity: 'info', device: gateway.ip, title: 'Confirm your router admin password is not the default', plain: 'Guardian found your router at ' + gateway.ip + '. It does not try passwords, so please confirm the admin login has been changed from the factory default.', why: 'Default router passwords are published online. Changing it is the single most important home-network fix.', steps: ['Open the router settings.', 'Go to "Administration" / "System" / "Password".', 'Set a strong, unique admin password (not the Wi-Fi password).'], routerLink: true }));
      if (gp[7547]) findings.push(newFinding({ id: 'router-tr069', severity: 'low', device: gateway.ip, title: 'ISP remote-management port is open on the router', plain: 'Your router has the TR-069 remote-management port (7547) open.', why: 'This port is used by ISPs but has had serious vulnerabilities.', steps: ['This is usually controlled by your internet provider.', 'If you manage your own router, look for "Remote management" / "TR-069 / CWMP" and disable it if unused.', 'Otherwise, ask your ISP whether it can be disabled.'], routerLink: true }));
    }

    const unknown = devices.filter((d) => !d.isThisDevice && !d.isGateway && !d.vendor && !d.name);
    if (unknown.length) findings.push(newFinding({ id: 'unknown-devices', severity: 'low', title: unknown.length + ' device' + (unknown.length > 1 ? 's' : '') + ' could not be identified', plain: 'Guardian found ' + unknown.length + ' device(s) it could not name: ' + unknown.map((d) => d.ip).join(', ') + '.', why: 'Unknown devices are usually your own gadgets, but an unfamiliar one could be an uninvited guest on your Wi-Fi.', steps: ['Walk through the device list and match each one to something you own.', 'If any device is not yours, change your Wi-Fi password immediately.'], routerLink: true }));

    // Airspace findings (merged into the same score)
    if (result.airspace) {
      const air = analyzeAirspace(result.airspace, { connectedSsid: wifi && wifi.ssid });
      for (let j = 0; j < air.length; j++) findings.push(air[j]);
    }

    let penalty = 0;
    for (let k = 0; k < findings.length; k++) penalty += SEVERITY_WEIGHT[findings[k].severity] || 0;
    const score = Math.max(0, Math.min(100, 100 - penalty));
    const grade = score >= 90 ? 'Excellent' : score >= 75 ? 'Good' : score >= 55 ? 'Fair' : score >= 35 ? 'At Risk' : 'Critical';

    const order = { critical: 0, high: 1, medium: 2, low: 3, info: 4 };
    findings.sort((a, b) => (order[a.severity] - order[b.severity]) || a.id.localeCompare(b.id));
    const counts = { critical: 0, high: 0, medium: 0, low: 0, info: 0 };
    findings.forEach((f) => { counts[f.severity]++; });

    return { findings: findings, score: score, grade: grade, counts: counts, routerUrl: routerUrl };
  }

  global.GuardianRules = {
    analyze: analyze,
    analyzeAirspace: analyzeAirspace,
    classifyWifiSec: classifyWifiSec,
    enrichPorts: enrichPorts,
    PORT_CATALOG: PORT_CATALOG,
    DEFAULT_PORTS: Object.keys(PORT_CATALOG).map(Number)
  };
})(window);
