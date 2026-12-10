# CDCI-ST Simulation Lab — Quickstart

Scenario-first consequence simulator for a town's core utilities. Everything
runs locally; nothing touches real systems.

## 1. Run it

**Windows:** double-click **`start.bat`**  ·  **Mac/Linux:** `./start.sh`

No setup, no install. The lab runs on the **Python standard library alone**
(Python 3.8+ on PATH) — nothing to `pip install`, no virtual environment, no
internet needed. The launcher opens your browser and serves on
**http://127.0.0.1:47811**.

Prefer to run it by hand? From this folder:

```
python -m simlab
```

> Phone access: install Tailscale on this machine and your phone, `tailscale up`
> on both, and open the `100.x` URL the launcher prints. Keep it on your private
> tailnet — don't port-forward.

## 2. A 5-minute drive

1. **Describe a scenario** — in the **Scenario Console**, click a preset (e.g.
   *Substation strike + water main dig-in*) or type your own in plain English,
   then **▶ Run Scenario**. Watch it auto-play on the sand table to
   **CATASTROPHIC**. (⌘/Ctrl-Enter runs it.)
2. **Launch a single attack** — in **Launch Physical Attack**, pick an event
   (Vehicle / Construction / Drone / Theft) and a target, then **Launch Event**.
   Facilities show status + a restoration timer; the cascade updates live.
3. **Defend** — toggle **Physical Safeguards** (bollards, counter-UAS, backup
   power, rapid response…), then re-run the same scenario and compare. Try
   *Defended: hardened grid* to see events blocked.
4. **Report** — **📄 Report** gives a printable assessment (severity, timeline,
   facility status, recommended safeguards).
5. **Cyber (optional)** — **⚙ Advanced** opens a MITRE ATT&CK cyber console +
   D3FEND defenses.
6. **Build a town** — **🧩 Builder**: add/remove/rename/position facilities
   (links auto-wire), then **Run in Simulator**. Save/Load as JSON.

## 3. Try your own words

- *"A drone strikes the power plant and then the substation."*
- *"Copper thieves degrade the substation and vandals hit the water pumping station."*
- *"A vehicle takes out the substation and saboteurs hit the fuel depot so the hospital runs dry."*

The parser works fully offline; set `ANANKOS_API_KEY` for AI parsing.

## 4. Run the test

```bash
python tests/test_cdci.py
```

## 5. Where to tinker

- **Attack catalog:** `simlab/data/events.json`
- **Safeguards:** `simlab/data/safeguards.json`
- **The town:** `simlab/data/site_cdci.json`
- **Cascade / consequence logic:** `simlab/world.py`
- **Presets:** `simlab/data/scenarios.json`

---
*Simulation only. Every facility and event is modeled in software.*
