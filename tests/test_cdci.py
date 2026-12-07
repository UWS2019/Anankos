"""CDCI-ST engine regression test: cascade, events, safeguards, cyber, repair,
and the natural-language scenario compiler.

Run:  python tests/test_cdci.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from simlab.engine import SimEngine      # noqa: E402
from simlab import scenario_nl           # noqa: E402

fails = []


def check(c, m):
    if not c:
        fails.append(m)


e = SimEngine()
check(e.derived["severity"] == "nominal", "baseline should be nominal")
check(len(e.town["facilities"]) == 9, "town should have 9 facilities")

# substation strike -> town-wide power + water loss
e.apply_event("vehicle", "sub")
check(not e.derived["grid_ok"] and not e.derived["water_ok"], "substation loss should drop grid + water")
check(e.derived["severity"] == "catastrophic", "substation loss should be catastrophic")

# repair restores
for _ in range(400):
    e.step()
check(e.derived["grid_ok"] and e.derived["severity"] == "nominal", "should recover after repair")

# safeguards block
e2 = SimEngine(); e2.deploy_safeguard("bollards", True)
r = e2.apply_event("vehicle", "sub")
check(r.get("blocked") and e2.derived["grid_ok"], "bollards should block the vehicle collision")

e3 = SimEngine(); e3.deploy_safeguard("backup_power", True); e3.apply_event("vehicle", "sub")
check(e3.derived["hospital_powered"], "backup power should keep the hospital up through a grid loss")

# fuel line dig-in drains hospital backup during a blackout
e4 = SimEngine(); e4.apply_event("vehicle", "sub"); e4.apply_event("digin", "fuel>hosp")
start = e4.derived["hospital_backup_min"]
for _ in range(30):
    e4.step()
check(e4.derived["hospital_backup_min"] < start, "severed fuel line should drain hospital reserve")

# cyber (advanced) block
e5 = SimEngine(); e5.deploy_cyber_defense("D3-BDI", True)
r = e5.apply_cyber("T1486", "tx")
check(r.get("blocked"), "segmentation should block ransomware")
e6 = SimEngine(); r = e6.apply_cyber("T1486", "tx")
check(not e6.derived["water_ok"], "ransomware on treatment should drop water")

# NL compiler
scn = scenario_nl.compile("A truck rams the substation and a crew cuts the water main to the hospital.", use_ai=False)
check(scn["steps"][0]["event"] == "vehicle" and scn["steps"][0]["target"] == "sub", "NL should target substation vehicle")
check(any(s.get("event") == "digin" for s in scn["steps"]), "NL should produce a dig-in")
e7 = SimEngine(); e7.load_scenario(scn)
for _ in range(10):
    e7.step()
check(e7.derived["severity"] in ("severe", "catastrophic"), "NL scenario should cause impact")
check(e7.scenario["done"], "scenario should complete")

# safeguards parsed from NL
scn2 = scenario_nl.compile("With bollards and counter-UAS deployed, a truck rams the substation.", use_ai=False)
check("bollards" in scn2["safeguards"] and "counter_uas" in scn2["safeguards"], "NL should parse safeguards")

if fails:
    print("FAIL:")
    for f in fails:
        print("  -", f)
    sys.exit(1)
print("PASS: CDCI-ST engine — cascade, events, safeguards, cyber, repair, NL scenarios ✓")
