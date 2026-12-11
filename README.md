# CDCI-ST Simulation Lab

**Civilian Defense Critical Infrastructure-Support Team — Simulation Lab.**

A scenario-first consequence simulator for a civilian town's core utilities. You
describe a physical threat in plain English — *"a truck rams the substation and a
construction crew cuts the water main to the hospital"* — and the lab compiles it
into a sequence of events and **auto-plays the cascade** on a live sand table,
showing outages, restoration times, and lives at risk. Built for training,
tabletop exercises, and resilience assessment.

> **Simulation only.** Every facility, event and consequence is modeled in
> software. Nothing here touches real infrastructure.

## The town (9 core-provider facilities)

Power Generation → Power Substation → everything downstream. Water Treatment →
Water Pumping → hospital + government. Fuel Depot → the hospital's backup
generators. Plus Hospital, Government Center, Airport, and Telecom.

The links carry **power / water / fuel / comms**, so damage cascades: knock out
the substation and the whole town goes dark (and water stops, since the pumps
need power); sever the fuel line during a blackout and the hospital's backup
generators run dry.

## Physical attacks (the primary palette)

Launch an event against a facility or a line between two facilities; it applies
damage with a **repair timer**, then the outage cascades until restored:

- **Vehicle collision** — a truck into a substation, pump house, fuel terminal…
- **Construction dig-in** — an excavator severs a buried power feeder, water main, or fuel line.
- **Drone strike / incursion** — a UAS hits a transformer, control building, or tank.
- **Theft / vandalism / sabotage** — copper theft, transformer gunfire, valve tampering, fuel siphoning.

## Physical safeguards (the defense layer)

Deploy protections and see the before/after — they **block**, **mitigate**
(reduce damage), **detect** (speed response), or add **resilience**:

bollards/barriers · buried-line markout & conduit · counter-UAS · fencing + CCTV ·
transformer ballistic/standoff shielding · backup power & fuel reserve ·
redundant feeders · rapid response / mutual aid.

## Scenario console (plain English)

Type a situation or click a preset → **Run Scenario**. The compiler maps it to
physical events (and optional cyber / safeguards) and plays them out with a live
narration strip.

- **On-device parser (default):** fully offline, no key.
- **Optional AI:** set `ANANKOS_API_KEY` (or `ANTHROPIC_API_KEY`) for richer
  free-form understanding; falls back to the parser. Disable with `ANANKOS_NL_AI=0`.

## Advanced (cyber)

The **⚙ Advanced** drawer keeps a cyber layer: MITRE ATT&CK techniques
(ransomware, DoS, loss of safety…) that damage a facility, countered by MITRE
D3FEND defenses you can deploy. Same cascade, cyber flavor.

## Run it

**Windows:** double-click **`start.bat`**  ·  **Mac/Linux:** `./start.sh`

No install, no setup — it runs on the **Python standard library alone**
(Python 3.8+), so there's nothing to `pip install`, no virtual environment, and
no internet needed. The launcher opens your browser and serves on
**http://127.0.0.1:47811**. You can also just run `python -m simlab` from this
folder. Reach it from your phone with Tailscale (install on both, `tailscale up`,
open the printed `100.x` URL — keep it on your private tailnet).

## Builder & report

- **🧩 Builder** (`/builder.html`) — compose a client's town from the facility
  library; links auto-wire; Save/Load as JSON; Run in the simulator.
- **📄 Report** — one-click printable assessment (severity, timeline, facility
  status, recommended safeguards).

## Layout

```
simlab/
  app.py          HTTP server (Python stdlib): REST + static hosting
  world.py        facility graph: cascade solver, repair, consequence scoring
  engine.py       events, safeguards, cyber, scenarios, report data
  scenario_nl.py  plain-English → event sequence (on-device parser + optional AI)
  report.py       printable assessment report
  data/           site_cdci.json, events.json, safeguards.json, cyber.json,
                  defenses.json (D3FEND), scenarios.json
web/
  index.html / app.js / city.js / premium.css   scenario-first dashboard
  builder.html / builder.js                      topology builder
tests/
  test_cdci.py    engine + scenario regression test
```

Config: `ANANKOS_PORT` (47811), `ANANKOS_TICK_SECONDS` (1.0), `ANANKOS_NL_AI`,
`ANANKOS_API_KEY`, `ANANKOS_NL_MODEL`.
