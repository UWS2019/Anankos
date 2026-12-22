# Anankos Guardian — Android (Capacitor) build guide

This is the mobile edition of Guardian, built with **Capacitor** so it reuses the
desktop app's UI and its entire rules/scoring engine. The only parts rewritten
natively are the four things that actually touch the phone's radios and sockets.

> **Status: phase 1 foundation.** The web layer (UI + rules engine + bridge) runs
> and is verified. The native Android scanning plugin (`plugins/guardian-scanner`)
> is written but must be **compiled and tested on a real Android device** — an
> emulator has no Wi-Fi/Bluetooth radios, so scans only produce real results on
> hardware.

---

## What you need (on your own machine)

- **Node.js 18+**
- **Android Studio** (Giraffe/Hedgehog or newer) with the Android SDK + an SDK
  Platform (API 34) and build tools
- **JDK 17** (bundled with recent Android Studio)
- A physical **Android phone** with USB debugging on (emulators can't scan radios)

## One-time setup

```bash
cd guardian-mobile
npm install

# Build the native plugin's TypeScript
npm --prefix plugins/guardian-scanner install
npm --prefix plugins/guardian-scanner run build

# Create the native Android project (generates the android/ folder)
npx cap add android
npx cap sync android
```

`cap add android` generates `guardian-mobile/android/`. The custom
`guardian-scanner` plugin and its permissions are picked up automatically from
`plugins/guardian-scanner` because it's a `file:` dependency in package.json.

### Generate the app icon + splash

Branded source art lives in `assets/` (`icon.png`, adaptive `icon-foreground.png`
/ `icon-background.png`, and `splash.png` / `splash-dark.png`). Turn it into the
Android mipmap/splash resources with:

```bash
npm run assets          # runs @capacitor/assets generate --android
npx cap sync android
```

Re-run this whenever you change the art in `assets/`.

## Run it on your phone

```bash
npx cap run android          # pick your connected device
# ...or open in Android Studio and press Run:
npx cap open android
```

## After you change the web UI (www/) or the engine

```bash
npx cap copy android         # fast: just copies www/
# or
npx cap sync android         # copies www/ AND re-links native plugins
```

## Build installable files

```bash
# Debug APK (sideload / hand to a tester)
cd android && ./gradlew assembleDebug
#   -> android/app/build/outputs/apk/debug/app-debug.apk

# Release bundle for Play Store (needs a signing key configured in Android Studio)
cd android && ./gradlew bundleRelease
#   -> android/app/build/outputs/bundle/release/app-release.aab
```

---

## Permissions the app asks for, and why

Android ties these scans to specific runtime permissions (the app requests them
on first use, and the native plugin re-checks before each scan):

| Permission | Why Guardian needs it |
|---|---|
| `ACCESS_FINE_LOCATION` | Android **requires** location to return Wi-Fi scan results and the connected network's security. We do **not** track location — it's purely the gate Android puts on Wi-Fi scanning. |
| `NEARBY_WIFI_DEVICES` (API 33+, `neverForLocation`) | The modern replacement that lets us survey nearby Wi-Fi without the location implication. |
| `BLUETOOTH_SCAN` (`neverForLocation`) + `BLUETOOTH_CONNECT` (API 31+) | Bluetooth LE airspace scan + reading paired device names. Flagged `neverForLocation` to reassure users and the Play reviewer. |
| `INTERNET` / `ACCESS_WIFI_STATE` | TCP socket sweep of your own subnet + reading the local IP/gateway. |
| `POST_NOTIFICATIONS` (API 33+) | Only to alert you when a *background* re-scan finds a new device or a risky exposed service. Not used during a normal foreground scan. |

A **first-run permission screen** (in `www/mobile.js`) explains each of these in
plain language and requests them before the first scan, so the OS prompts don't
appear out of nowhere. It only shows on the device, and only until permissions
are granted.

For the Play listing, the justification is the same as **Fing** (the established
home-network scanner): this is a defensive auditing tool for the user's **own**
network. Keep the Data Safety form honest — no data leaves the device; nothing is
collected.

---

## What works on Android vs. desktop (honest differences)

| Capability | Android | Note |
|---|---|---|
| Bluetooth / BLE airspace | ✅ full | Live advertisement scanning — as good or better than desktop. |
| Nearby Wi-Fi survey + evil-twin detection | ✅ full | Needs location permission; Android throttles repeat scans. |
| Connected Wi-Fi security | ✅ | Read from scan-result capabilities. |
| Device discovery (TCP sweep + ports) | ✅ works | Socket-based; same logic as desktop. |
| **Device naming** | ✅ via mDNS | Android 10+ blocks the ARP table (no MAC/vendor without root), so Guardian recovers friendly names with **mDNS/Bonjour** discovery (`NsdManager`) — AirPlay, Chromecast, printers, SMB, HomeKit, etc. Devices that advertise nothing still show by IP + open-port fingerprint. |
| "Harden this PC" (firewall toggle) | ❌ hidden | No equivalent on Android; the button is removed on mobile. |
| Scheduled background re-scans | ✅ WorkManager | Periodic background sweep (Android's 15-min minimum). Raises a **notification** when a new device joins or a device exposes a risky service (Telnet, RDP, VNC, open ADB, SMB). Full score/findings are still computed in-app on next open. Managed from the Operator console. |
| Live Monitor CPU/RAM gauges | ⏳ phase 2 | Desktop-centric; device-presence grid still works from the last scan. |
| Export HTML / JSON | ✅ via Share sheet | PDF: export HTML then "Print → Save as PDF". |

## Project layout

```
guardian-mobile/
├── capacitor.config.json       app id, name, webDir
├── package.json                Capacitor deps + the local plugin
├── www/                        the app (reused desktop UI + engine)
│   ├── index.html
│   ├── styles.css              desktop styles + mobile/touch media queries + onboarding
│   ├── renderer.js             UI logic (shared with desktop)
│   ├── mobile.js               first-run permission onboarding (native only)
│   └── engine/
│       ├── rules.js            the "brain": analyze() + score (Node-free port)
│       ├── debrief.js          paste-into-any-LLM prompt
│       ├── report.js           branded HTML report for Share/Export
│       └── bridge.js           window.guardian → native plugin (+ web demo fallback)
├── assets/                     icon + splash source art (for `npm run assets`)
├── plugins/guardian-scanner/   the native scanning plugin
│   ├── src/                    TypeScript interface + web stub
│   └── android/.../            Kotlin:
│       ├── GuardianScannerPlugin.kt   sweep / wifi / ble / mdns / schedule bridge
│       ├── NetUtils.kt                shared socket + subnet helpers
│       ├── MdnsScanner.kt             NsdManager device-name discovery
│       └── GuardianWorker.kt          background re-scan + notifications (WorkManager)
└── android/                    generated by `npx cap add android` (not committed)
```

## iOS later

The same `www/` runs on iOS with `npx cap add ios`, but Apple blocks third-party
Wi-Fi scanning and local-network device enumeration almost entirely. An iOS build
would lean on Bluetooth + the connected network's security + mDNS discovery, and
drop the full device sweep. That's why Android is first.
