"""CDCI-ST world model — a simple facility graph with physical damage/repair.

A town is a set of facilities (nodes) connected by typed links (power / water /
fuel / comms). Physical events (vehicle collision, construction dig-in, drone
strike, theft/vandalism) damage a facility or cut a link; each has a repair
timer. The solver propagates resource availability through the graph and scores
the civilian consequence. Physical safeguards (barriers, counter-UAS, backup
power, redundant feeders, rapid response, …) block / mitigate / shorten events.

This replaces the ICS device-level model with something deliberately simpler
and physical-first. Cyber (ATT&CK/D3FEND) lives in the Advanced console and
acts on the same facility conditions.
"""
from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path

DATA = Path(__file__).parent / "data"

# condition thresholds
OFFLINE = 0.1    # at/below this a facility produces nothing
DEGRADED = 0.7   # below this it runs at reduced capacity

# --- facility roster (CDCI-ST) ----------------------------------------------
# kind -> display defaults; behavior is in solve() keyed by kind.
FACILITY_KINDS = {
    "power_gen":       {"label": "Power Generation",   "icon": "power_gen",  "cat": "power"},
    "substation":      {"label": "Power Substation",   "icon": "substation", "cat": "power"},
    "water_treatment": {"label": "Water Treatment",    "icon": "water_tx",   "cat": "water"},
    "water_pumping":   {"label": "Water Pumping",      "icon": "water_pump", "cat": "water"},
    "fuel_depot":      {"label": "Fuel Depot",         "icon": "fuel",       "cat": "fuel"},
    "hospital":        {"label": "Hospital",           "icon": "hospital",   "cat": "care"},
    "government":      {"label": "Government Center",   "icon": "government", "cat": "civic"},
    "airport":         {"label": "Airport",            "icon": "airport",    "cat": "transport"},
    "telecom":         {"label": "Telecom",            "icon": "telecom",    "cat": "comms"},
}


def default_town():
    """The reference CDCI-ST town (loaded from site_cdci.json)."""
    return deepcopy(json.loads((DATA / "site_cdci.json").read_text(encoding="utf-8")))


def load_event_types():
    return {e["id"]: e for e in json.loads((DATA / "events.json").read_text(encoding="utf-8"))["events"]}


def load_safeguards():
    return {s["id"]: s for s in json.loads((DATA / "safeguards.json").read_text(encoding="utf-8"))["safeguards"]}


# --- solver -----------------------------------------------------------------
def _cond(fac):
    return fac.get("condition", 1.0)


def _alive(fac):
    return _cond(fac) > OFFLINE


def _link_ok(links, src, dst, cut_bypass):
    for ln in links:
        if ln["src"] == src and ln["dst"] == dst:
            return (not ln.get("cut")) or cut_bypass
    return True  # no such link modeled = not a constraint


def solve(town, safeguards_on, advance=False):
    """Compute per-facility availability + civilian consequence. Returns a
    `derived` dict consumed by the engine/UI/report."""
    fac = town["facilities"]
    links = town["links"]
    sg = set(safeguards_on or [])
    backup = "backup_power" in sg      # critical loads ride through power loss
    cut_bypass = "redundant_feed" in sg  # a single cut line is bypassed

    def get(kind):
        return next((f for f in fac.values() if f["kind"] == kind), None)

    gen, sub = get("power_gen"), get("substation")
    tx, pump = get("water_treatment"), get("water_pumping")
    fuel, hosp = get("fuel_depot"), get("hospital")
    govt, apt, tel = get("government"), get("airport"), get("telecom")

    # --- power ---
    gen_ok = bool(gen and _alive(gen))
    gen_mw = (gen["params"].get("capacity_mw", 120) * _cond(gen)) if gen_ok else 0.0
    sub_fed = gen_ok and (not sub or _link_ok(links, gen["id"], sub["id"], cut_bypass))
    grid_ok = bool(sub and _alive(sub) and sub_fed)

    def powered(f):
        if not f:
            return False
        if grid_ok and _link_ok(links, sub["id"], f["id"], cut_bypass) and _alive(f):
            return True
        return backup and f["kind"] in ("hospital", "government", "water_pumping", "water_treatment") and _alive(f)

    # --- water ---
    tx_ok = bool(tx and _alive(tx) and powered(tx))
    pump_fed = tx_ok and (not pump or _link_ok(links, tx["id"], pump["id"], cut_bypass))
    water_out = bool(pump and _alive(pump) and powered(pump) and pump_fed)

    def watered(f):
        return bool(water_out and f and _link_ok(links, pump["id"], f["id"], cut_bypass))

    # --- fuel ---
    fuel_ok = bool(fuel and _alive(fuel))

    # --- comms ---
    comms_ok = bool(tel and _alive(tel) and powered(tel))

    # --- hospital (backup generator on fuel) ---
    hosp_params = hosp["params"] if hosp else {}
    reserve = hosp_params.get("backup_fuel_min", 240.0)
    grid_h = powered(hosp)
    on_backup = bool(hosp and _alive(hosp) and not grid_h and reserve > 0)
    # with a working fuel depot the reserve is effectively refuelable
    if advance and on_backup and not (fuel_ok and _link_ok(links, fuel["id"], hosp["id"], cut_bypass)):
        reserve = max(0.0, reserve - 1.0)
        hosp_params["backup_fuel_min"] = reserve
    hosp_powered = bool(hosp and _alive(hosp) and (grid_h or (on_backup and reserve > 0)))
    hosp_water = watered(hosp)

    # --- consequence scoring ---
    lives, notes = 0, []
    if hosp:
        if not hosp_powered:
            lives += 45; notes.append("hospital lost all power (ICU/OR/ventilators)")
        elif on_backup and reserve <= 20:
            lives += 18; notes.append(f"hospital on backup generator, ~{int(reserve)} min reserve")
        if not hosp_water:
            lives += 20; notes.append("hospital water loss (sterilization/dialysis impaired)")
    if not water_out:
        notes.append("public water supply lost")
    if govt and not (powered(govt) and watered(govt)):
        notes.append("government center degraded — continuity impacted")

    pop_no_power = 85 if not grid_ok else 0
    pop_no_water = 80 if not water_out else 0

    airport_status = "closed" if (apt and (not powered(apt) or not _alive(apt))) \
        else ("degraded" if (apt and not comms_ok) else "open")
    if apt and airport_status == "closed":
        notes.append("airport closed")

    sev = _severity(lives, grid_ok, water_out, airport_status, govt and powered(govt))

    # per-facility status for the map/report
    status = {}
    for fid, f in fac.items():
        k = f["kind"]
        if k == "power_gen":
            st = "ok" if gen_ok and _cond(f) >= DEGRADED else ("degraded" if gen_ok else "down")
        elif k == "substation":
            st = "ok" if grid_ok and _cond(f) >= DEGRADED else ("degraded" if grid_ok else "down")
        elif k == "water_treatment":
            st = "ok" if tx_ok and _cond(f) >= DEGRADED else ("degraded" if tx_ok else "down")
        elif k == "water_pumping":
            st = "ok" if water_out and _cond(f) >= DEGRADED else ("degraded" if water_out else "down")
        elif k == "fuel_depot":
            st = "ok" if fuel_ok and _cond(f) >= DEGRADED else ("degraded" if fuel_ok else "down")
        elif k == "hospital":
            st = "down" if not hosp_powered else ("degraded" if (on_backup or not hosp_water) else "ok")
        elif k == "government":
            st = "ok" if (powered(f) and watered(f)) else ("degraded" if powered(f) else "down")
        elif k == "airport":
            st = {"open": "ok", "degraded": "degraded", "closed": "down"}[airport_status]
        elif k == "telecom":
            st = "ok" if comms_ok and _cond(f) >= DEGRADED else ("degraded" if comms_ok else "down")
        else:
            st = "ok"
        status[fid] = {"status": st, "condition": round(_cond(f), 2),
                       "repair_min": round(f.get("repair_min", 0.0))}

    # Per-facility loss of a connected utility (water / fuel / comms). A facility
    # that is wired for a resource but isn't receiving it — because the hub that
    # produces it is down, OR its supply line is cut — is degraded locally.
    # Power is already propagated by the grid solver above, so it is excluded.
    # This is what makes a telecom outage show up at EVERY connected facility
    # (not just the airport), and a single severed line show up at just one.
    _RES_LABEL = {"water": "water", "fuel": "fuel", "comms": "comms/network"}
    _produced = {"water": water_out, "fuel": fuel_ok, "comms": comms_ok}
    town_outage = set()
    local_loss = False
    for fid, f in fac.items():
        for res in ("water", "fuel", "comms"):
            feeds = [ln for ln in links
                     if ln.get("dst") == fid and ln.get("resource") == res]
            if not feeds:
                continue  # not wired for this resource
            receiving = _produced[res] and any(
                not (ln.get("cut") and not cut_bypass) for ln in feeds)
            if receiving:
                continue
            if status[fid]["status"] == "ok":
                status[fid]["status"] = "degraded"
            local_loss = True
            if _produced[res]:
                notes.append(f"{f['name']} lost {_RES_LABEL[res]} supply (line severed)")
            else:
                town_outage.add(res)   # hub down -> summarize once, below
    for res in sorted(town_outage):
        if res == "water":
            continue  # already reported as "public water supply lost"
        notes.append(f"town-wide {_RES_LABEL[res]} outage")
    if local_loss and SEV_RANK[sev] < SEV_RANK["degraded"]:
        sev = "degraded"

    return {
        "grid_ok": grid_ok, "generation_mw": round(gen_mw, 0),
        "water_ok": water_out, "fuel_ok": fuel_ok, "comms_ok": comms_ok,
        "hospital_powered": hosp_powered, "hospital_on_backup": on_backup,
        "hospital_backup_min": round(reserve), "hospital_water": hosp_water,
        "airport_status": airport_status,
        "lives_at_risk": lives, "pop_no_power_pct": pop_no_power, "pop_no_water_pct": pop_no_water,
        "severity": sev, "consequence_notes": notes,
        "facility_status": status,
    }


SEV_RANK = {"nominal": 0, "degraded": 1, "severe": 2, "catastrophic": 3}


def _severity(lives, grid_ok, water_ok, airport_status, govt_ok):
    if lives >= 60 or (not grid_ok and not water_ok):
        return "catastrophic"
    if lives >= 25 or not water_ok or airport_status == "closed":
        return "severe"
    if lives > 0 or not grid_ok or airport_status == "degraded" or govt_ok is False:
        return "degraded"
    return "nominal"


# --- repair ticking ---------------------------------------------------------
def tick_repairs(town):
    """Advance one minute of repair across facilities and links."""
    for f in town["facilities"].values():
        if f.get("repair_min", 0) > 0:
            f["repair_min"] = max(0.0, f["repair_min"] - 1.0)
            if f["repair_min"] == 0:
                f["condition"] = 1.0
    for ln in town["links"]:
        if ln.get("cut") and ln.get("repair_min", 0) > 0:
            ln["repair_min"] = max(0.0, ln["repair_min"] - 1.0)
            if ln["repair_min"] == 0:
                ln["cut"] = False
