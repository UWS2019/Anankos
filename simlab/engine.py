"""CDCI-ST Simulation Lab engine.

Facility-graph world (world.py) driven by physical attacks (events) and
physical safeguards, with a slim cyber/D3FEND layer for the Advanced console.
Scenarios compiled from plain English auto-play one step per tick.
"""
from __future__ import annotations

import json
import re
import time
from copy import deepcopy
from pathlib import Path

from . import world

DATA = Path(__file__).parent / "data"
_HEX_COLOR = re.compile(r"^#[0-9A-Fa-f]{3,8}$")
MILESTONES = {
    "blackout": "Town-wide power loss",
    "water_loss": "Public water supply lost",
    "hospital_dark": "Hospital lost all power",
    "airport_closed": "Airport closed",
    "govt_down": "Government center offline",
}


def _repair_mid(et):
    r = et.get("repair", [120, 240])
    return (r[0] + r[1]) / 2.0


class SimEngine:
    def __init__(self):
        self.event_types = world.load_event_types()
        self.safeguards = world.load_safeguards()
        self.cyber = {t["id"]: t for t in json.loads((DATA / "cyber.json").read_text(encoding="utf-8"))["techniques"]}
        self.defenses = {d["id"]: d for d in json.loads((DATA / "defenses.json").read_text(encoding="utf-8"))["defenses"]}
        self.econ = json.loads((DATA / "economics.json").read_text(encoding="utf-8"))
        # engagement/branding metadata for the assessment report (persists across resets)
        self.report_meta = {
            "firm": "CDCI-ST",
            "firm_full": "Civilian Defense Critical Infrastructure-Support Team",
            "client": "", "site": "", "prepared_by": "", "engagement": "",
            "classification": "CONFIDENTIAL — FOR CLIENT USE",
            "accent": "#0f766e",
        }
        self.reset()

    def set_report_meta(self, payload):
        allowed = {"firm", "firm_full", "client", "site", "prepared_by",
                   "engagement", "classification", "accent"}
        for k, v in (payload or {}).items():
            if k not in allowed or not isinstance(v, str):
                continue
            v = v.strip()
            # accent is rendered raw into report CSS/SVG — only accept a hex color
            if k == "accent" and not _HEX_COLOR.match(v):
                continue
            # bound free-text fields so a client cannot store unbounded data
            self.report_meta[k] = v[:200]
        return {"ok": True, "meta": self.report_meta}

    # -- lifecycle -----------------------------------------------------------
    def reset(self):
        self.load_town(world.default_town(), msg="Simulation reset. Town nominal.")

    def load_town(self, town, msg="Town loaded."):
        self.town = town
        self._pristine_town = deepcopy(town)  # clean baseline for headless comparisons
        self.tick = 0
        self.running = False
        self.events = []
        self.safeguards_on = set()
        self.cyber_def_on = set()
        self.score = {"attempts": 0, "blocked": 0, "mitigated": 0, "hit": 0}
        self.scenario = None
        self.started_at = time.time()
        self.peak_lives = 0
        self.worst_sev = "nominal"
        self.milestones = {}
        self._last_sev = "nominal"
        self.derived = {}
        self._log("system", "SIM", msg, "info")
        self._recompute()
        return {"ok": True}

    def _log(self, source, tag, message, level="info"):
        self.events.append({"tick": self.tick, "ts": time.time(), "source": source,
                            "tag": tag, "level": level, "message": message})
        if len(self.events) > 500:
            self.events = self.events[-500:]

    # -- physical events -----------------------------------------------------
    def _deployed_blocks(self, etype_id):
        return [s for s in self.safeguards_on
                if etype_id in self.safeguards[s].get("blocks", [])]

    def _deployed_tag(self, etype_id, key):
        return [s for s in self.safeguards_on
                if etype_id in self.safeguards[s].get(key, [])]

    def apply_event(self, etype_id, target):
        """target: a facility id, or 'src>dst' for a link event."""
        et = self.event_types.get(etype_id)
        if not et:
            return {"ok": False, "error": f"unknown event {etype_id}"}
        is_link = et["scope"] == "link"
        label = self._target_label(et, target, is_link)
        if label is None:
            return {"ok": False, "error": "invalid target"}

        self.score["attempts"] += 1
        blocks = self._deployed_blocks(etype_id)
        if blocks:
            sg = self.safeguards[blocks[0]]
            self.score["blocked"] += 1
            self._log("defense", "BLOCKED", f"{et['name']} on {label} BLOCKED by {sg['name']}.", "defense")
            self._recompute()
            return {"ok": False, "blocked": True, "by": sg["name"]}

        mitig = self._deployed_tag(etype_id, "mitigates")
        detect = self._deployed_tag(etype_id, "detects")
        repair = _repair_mid(et)
        if "rapid_response" in self.safeguards_on:
            repair *= self.safeguards["rapid_response"].get("repair_factor", 0.5)
        if detect:
            repair *= 0.6
        damage = et["damage"]
        if mitig and damage == "offline":
            damage = "degraded"
            repair *= 0.7

        self._apply_damage(et, target, is_link, damage, repair)

        narr = self._narrate(et, target, is_link)
        self.score["mitigated" if (mitig or detect) else "hit"] += 1
        self._log("attacker", et["name"], narr, "attack")
        if mitig:
            self._log("defense", "MITIGATED", f"{self.safeguards[mitig[0]]['name']} limited the damage.", "defense")
        if detect:
            self._log("defense", "DETECTED", f"{self.safeguards[detect[0]]['name']} sped the response.", "detect")
        self._recompute()
        return {"ok": True, "message": narr}

    def _target_label(self, et, target, is_link):
        if is_link:
            ln = self._find_link(target)
            if not ln:
                return None
            return f"{self.town['facilities'][ln['src']]['name']} → {self.town['facilities'][ln['dst']]['name']}"
        f = self.town["facilities"].get(target)
        return f["name"] if f else None

    def _find_link(self, target):
        if isinstance(target, dict):
            src, dst = target.get("src"), target.get("dst")
        elif isinstance(target, str) and ">" in target:
            src, dst = target.split(">", 1)
        else:
            return None
        return next((ln for ln in self.town["links"] if ln["src"] == src and ln["dst"] == dst), None)

    def _apply_damage(self, et, target, is_link, damage, repair):
        if is_link:
            ln = self._find_link(target)
            ln["cut"] = True
            ln["repair_min"] = max(ln.get("repair_min", 0), repair)
        else:
            f = self.town["facilities"][target]
            f["condition"] = 0.0 if damage == "offline" else min(f.get("condition", 1.0), 0.5)
            f["repair_min"] = max(f.get("repair_min", 0), repair)

    def _narrate(self, et, target, is_link):
        if is_link:
            ln = self._find_link(target)
            return et["narr"].format(resource=ln["resource"],
                                     dst_name=self.town["facilities"][ln["dst"]]["name"],
                                     src_name=self.town["facilities"][ln["src"]]["name"])
        return et["narr"].format(name=self.town["facilities"][target]["name"])

    # -- physical safeguards -------------------------------------------------
    def deploy_safeguard(self, sid, on):
        if sid not in self.safeguards:
            return {"ok": False, "error": "unknown safeguard"}
        s = self.safeguards[sid]
        (self.safeguards_on.add if on else self.safeguards_on.discard)(sid)
        self._log("blue", "SAFEGUARD", f"{s['name']} {'DEPLOYED' if on else 'stood down'}.", "defense")
        self._recompute()
        return {"ok": True}

    # -- cyber (advanced) ----------------------------------------------------
    def apply_cyber(self, tech_id, facility_id):
        t = self.cyber.get(tech_id)
        f = self.town["facilities"].get(facility_id)
        if not t or not f:
            return {"ok": False, "error": "unknown technique/facility"}
        self.score["attempts"] += 1
        countering = [d for d in self.cyber_def_on if d in t.get("counters", [])]
        blocks = [d for d in countering if self.defenses[d]["mode"] == "block"]
        if blocks:
            self.score["blocked"] += 1
            self._log("defense", "BLOCKED", f"{t['name']} on {f['name']} BLOCKED by {self.defenses[blocks[0]]['name']}.", "defense")
            self._recompute()
            return {"ok": False, "blocked": True}
        detect = [d for d in countering if self.defenses[d]["mode"] == "detect"]
        f["condition"] = 0.0 if t["effect"] == "offline" else min(f.get("condition", 1.0), 0.5)
        f["repair_min"] = max(f.get("repair_min", 0), t.get("repair", 180))
        self.score["mitigated" if detect else "hit"] += 1
        self._log("attacker", t["id"], f"Cyber: {t['name']} — {f['name']} {t['effect']}.", "attack")
        if detect:
            self._log("defense", "DETECTED", f"{self.defenses[detect[0]]['name']} flagged the intrusion.", "detect")
        self._recompute()
        return {"ok": True}

    def deploy_cyber_defense(self, did, on):
        if did not in self.defenses:
            return {"ok": False, "error": "unknown defense"}
        (self.cyber_def_on.add if on else self.cyber_def_on.discard)(did)
        self._log("blue", "D3FEND", f"{self.defenses[did]['name']} {'DEPLOYED' if on else 'stood down'}.", "defense")
        self._recompute()
        return {"ok": True}

    def restore_all(self):
        for f in self.town["facilities"].values():
            f["condition"] = 1.0; f["repair_min"] = 0.0
        for ln in self.town["links"]:
            ln["cut"] = False; ln["repair_min"] = 0.0
        self._log("operator", "RESTORE", "All facilities and lines restored.", "info")
        self._recompute()
        return {"ok": True}

    # -- tick / recompute ----------------------------------------------------
    def step(self):
        self.tick += 1
        world.tick_repairs(self.town)
        self._recompute(advance=True)
        if self.scenario and not self.scenario["done"]:
            self._fire_scenario_step()

    def _recompute(self, advance=False):
        self.derived = world.solve(self.town, self.safeguards_on, advance=advance)
        self.derived["tick"] = self.tick
        self._track(advance)

    def _track(self, advance):
        d = self.derived
        self.peak_lives = max(self.peak_lives, d["lives_at_risk"])
        if world.SEV_RANK[d["severity"]] > world.SEV_RANK[self.worst_sev]:
            self.worst_sev = d["severity"]
        conds = {
            "blackout": not d["grid_ok"], "water_loss": not d["water_ok"],
            "hospital_dark": not d["hospital_powered"],
            "airport_closed": d["airport_status"] == "closed",
            "govt_down": any(s["kind"] == "government" and self.derived["facility_status"][fid]["status"] == "down"
                             for fid, s in self.town["facilities"].items()),
        }
        for k, on in conds.items():
            if on and k not in self.milestones:
                self.milestones[k] = self.tick
        if advance and d["severity"] != self._last_sev:
            notes = "; ".join(d["consequence_notes"]) or "systems recovering"
            self._log("town", "CONSEQUENCE", f"Town status → {d['severity'].upper()}: {notes}",
                      "alert" if world.SEV_RANK[d["severity"]] >= 2 else "warn")
            self._last_sev = d["severity"]

    # -- scenarios -----------------------------------------------------------
    def load_scenario(self, scn):
        self.load_town(world.default_town(), msg=f"Scenario loaded: {scn.get('title', 'scenario')}.")
        for sid in scn.get("safeguards", []):
            if sid in self.safeguards:
                self.safeguards_on.add(sid)
        if scn.get("safeguards"):
            self._log("scenario", "SETUP", "Safeguards: " + ", ".join(
                self.safeguards[s]["name"] for s in scn["safeguards"] if s in self.safeguards), "defense")
        self.scenario = {"title": scn.get("title", "Scenario"), "narrative": scn.get("narrative", ""),
                         "source": scn.get("source", "on-device"), "steps": scn.get("steps", []),
                         "cursor": 0, "total": len(scn.get("steps", [])), "done": not scn.get("steps")}
        self._log("scenario", "BRIEF", scn.get("narrative", "") or scn.get("title", ""), "info")
        self.running = True
        self._recompute()
        return {"ok": True, "steps": self.scenario["total"], "title": self.scenario["title"],
                "source": self.scenario["source"]}

    def _fire_scenario_step(self):
        sc = self.scenario
        if sc["cursor"] >= len(sc["steps"]):
            sc["done"] = True
            self._log("scenario", "BRIEF", "Scenario playthrough complete.", "info")
            return
        step = sc["steps"][sc["cursor"]]; sc["cursor"] += 1
        if step.get("text"):
            self._log("scenario", "STEP", step["text"], "attack")
        op = step.get("op")
        if op == "event":
            self.apply_event(step["event"], step["target"])
        elif op == "cyber":
            self.apply_cyber(step["technique"], step["facility"])
        if sc["cursor"] >= len(sc["steps"]):
            sc["done"] = True
            self._log("scenario", "BRIEF", "Scenario playthrough complete.", "info")

    # -- defended vs undefended comparison -----------------------------------
    _ST_RANK = {"ok": 0, "degraded": 1, "down": 2}
    _RESILIENCE = ("backup_power", "redundant_feed", "rapid_response")

    def recommended_safeguards(self, scn):
        """The modeled 'defended posture' for a scenario: safeguards that counter
        the events it uses, plus generic resilience, plus any the scenario names."""
        events_used = {s["event"] for s in scn.get("steps", []) if s.get("op") == "event"}
        rel = set()
        for sid, s in self.safeguards.items():
            for key in ("blocks", "mitigates", "detects"):
                if events_used & set(s.get(key, [])):
                    rel.add(sid)
        rel |= {r for r in self._RESILIENCE if r in self.safeguards}
        rel |= {s for s in scn.get("safeguards", []) if s in self.safeguards}
        return rel

    def _sim_run(self, scn, safeguards, cap=1200):
        """Run one compiled scenario headlessly to settlement; return metrics.
        Uses a throwaway engine so live state is untouched."""
        eng = SimEngine()
        eng.load_town(deepcopy(getattr(self, "_pristine_town", None) or world.default_town()))
        for sid in safeguards:
            if sid in eng.safeguards:
                eng.safeguards_on.add(sid)
        eng._recompute()
        for step in scn.get("steps", []):
            if step.get("op") == "event":
                eng.apply_event(step["event"], step["target"])
            elif step.get("op") == "cyber":
                eng.apply_cyber(step["technique"], step["facility"])

        peak_lives = 0
        worst = "nominal"
        peak_pow = peak_wat = 0
        outage_min = 0
        pm_no_power = pm_no_water = 0.0  # population-% minutes (pct * minutes)
        worst_fac = {fid: "ok" for fid in eng.town["facilities"]}
        ms = {"blackout": None, "water_loss": None, "hospital_dark": None, "airport_closed": None}
        restore = None
        while True:
            d = eng.derived
            peak_lives = max(peak_lives, d["lives_at_risk"])
            if world.SEV_RANK[d["severity"]] > world.SEV_RANK[worst]:
                worst = d["severity"]
            peak_pow = max(peak_pow, d["pop_no_power_pct"])
            peak_wat = max(peak_wat, d["pop_no_water_pct"])
            pm_no_power += d["pop_no_power_pct"]  # 1 minute per tick
            pm_no_water += d["pop_no_water_pct"]
            for fid, s in d["facility_status"].items():
                if s["status"] == "down":
                    outage_min += 1
                if self._ST_RANK[s["status"]] > self._ST_RANK[worst_fac.get(fid, "ok")]:
                    worst_fac[fid] = s["status"]
            conds = {"blackout": not d["grid_ok"], "water_loss": not d["water_ok"],
                     "hospital_dark": not d["hospital_powered"],
                     "airport_closed": d["airport_status"] == "closed"}
            for k, on in conds.items():
                if on and ms[k] is None:
                    ms[k] = eng.tick
            remaining = any(f.get("repair_min", 0) > 0 for f in eng.town["facilities"].values()) \
                or any(ln.get("cut") and ln.get("repair_min", 0) > 0 for ln in eng.town["links"])
            if not remaining:
                restore = eng.tick
                break
            if eng.tick >= cap:
                restore = None
                break
            eng.step()

        return {
            "worst_severity": worst, "peak_lives_at_risk": peak_lives,
            "peak_pop_no_power_pct": peak_pow, "peak_pop_no_water_pct": peak_wat,
            "outage_facility_min": outage_min,
            "pm_no_power": pm_no_power, "pm_no_water": pm_no_water,
            "restore_min": restore, "restore_capped": restore is None, "restore_cap": cap,
            "milestones": ms, "score": dict(eng.score),
            "facility_worst": [{"id": fid, "name": eng.town["facilities"][fid]["name"],
                                "kind": eng.town["facilities"][fid]["kind"], "status": st}
                               for fid, st in worst_fac.items()],
        }

    def _population(self):
        try:
            return int(self.town.get("population") or self.econ.get("population_default", 120000))
        except (TypeError, ValueError):
            return self.econ.get("population_default", 120000)

    def _economic_loss(self, m, pop):
        """Monetize a run's population-hours (no power / no water) and
        facility-outage-hours. Lives-at-risk are never priced."""
        e = self.econ
        power = (m["pm_no_power"] / 100.0 / 60.0) * pop * e.get("cost_per_person_hour_no_power", 0)
        water = (m["pm_no_water"] / 100.0 / 60.0) * pop * e.get("cost_per_person_hour_no_water", 0)
        facility = (m["outage_facility_min"] / 60.0) * e.get("facility_outage_cost_per_hour", 0)
        return {"power": round(power), "water": round(water),
                "facility": round(facility), "total": round(power + water + facility)}

    def _economics(self, undef, deff, rec):
        pop = self._population()
        capex = self.econ.get("safeguard_capex", {})
        invest = sum(capex.get(sid, 0) for sid in rec)
        u_loss = self._economic_loss(undef, pop)
        d_loss = self._economic_loss(deff, pop)
        avoided = u_loss["total"] - d_loss["total"]
        net = avoided - invest
        ratio = round(avoided / invest, 1) if invest > 0 else None
        return {"currency": self.econ.get("currency", "$"), "population": pop,
                "undefended_loss": u_loss, "defended_loss": d_loss,
                "avoided_loss": avoided, "investment": invest,
                "net_benefit": net, "benefit_cost_ratio": ratio,
                "capex": [{"id": sid, "name": self.safeguards[sid]["name"], "cost": capex.get(sid, 0)}
                          for sid in sorted(rec)]}

    def compare_scenario(self, scn):
        """Run the scenario undefended and under the recommended posture; return
        both columns, the safeguard ROI deltas, and the consequence economics."""
        rec = self.recommended_safeguards(scn)
        undef = self._sim_run(scn, set())
        deff = self._sim_run(scn, rec)

        def restore_val(m):
            return (m["restore_cap"] if m["restore_capped"] else m["restore_min"]) or 0

        deltas = {
            "lives_avoided": undef["peak_lives_at_risk"] - deff["peak_lives_at_risk"],
            "pop_power_pts": undef["peak_pop_no_power_pct"] - deff["peak_pop_no_power_pct"],
            "pop_water_pts": undef["peak_pop_no_water_pct"] - deff["peak_pop_no_water_pct"],
            "outage_min_avoided": undef["outage_facility_min"] - deff["outage_facility_min"],
            "restore_faster_min": restore_val(undef) - restore_val(deff),
            "attacks_stopped": deff["score"].get("blocked", 0) + deff["score"].get("mitigated", 0),
            "attacks_total": deff["score"].get("attempts", 0),
            "sev_from": undef["worst_severity"], "sev_to": deff["worst_severity"],
        }
        return {
            "title": scn.get("title", "Scenario"),
            "narrative": scn.get("narrative", ""),
            "source": scn.get("source", "on-device"),
            "safeguards_modeled": [{"id": s, "name": self.safeguards[s]["name"]}
                                   for s in sorted(rec)],
            "undefended": undef, "defended": deff, "deltas": deltas,
            "economics": self._economics(undef, deff, rec),
        }

    # -- report --------------------------------------------------------------
    def build_report(self):
        d = self.derived
        timeline = [{"tick": e["tick"], "message": e["message"]}
                    for e in self.events if e["tag"] == "CONSEQUENCE"]
        actions = [{"tick": e["tick"], "tag": e["tag"], "message": e["message"]}
                   for e in self.events if e["source"] in ("attacker", "scenario") and e["tag"] != "BRIEF"]
        milestones = [{"key": k, "label": MILESTONES[k], "tick": self.milestones[k]}
                      for k in sorted(self.milestones, key=lambda x: self.milestones[x])]
        facs = []
        for fid, f in self.town["facilities"].items():
            st = d["facility_status"].get(fid, {})
            facs.append({"name": f["name"], "kind": world.FACILITY_KINDS[f["kind"]]["label"],
                         "status": st.get("status", "ok"), "repair_min": st.get("repair_min", 0)})
        s = self.score

        # embed a defended-vs-undefended comparison for the active scenario
        scn = None
        if self.scenario and self.scenario.get("steps"):
            scn = {"title": self.scenario.get("title", "Scenario"),
                   "narrative": self.scenario.get("narrative", ""),
                   "source": self.scenario.get("source", "on-device"),
                   "steps": self.scenario["steps"], "safeguards": sorted(self.safeguards_on)}
        comparison = self.compare_scenario(scn) if scn else None

        # prioritized remediation: rank the not-yet-deployed safeguards
        events_used = {st["event"] for st in (scn["steps"] if scn else []) if st.get("op") == "event"}

        def _priority(sid):
            sg = self.safeguards[sid]
            blocks = events_used & set(sg.get("blocks", []))
            mitig = events_used & set(sg.get("mitigates", []))
            det = events_used & set(sg.get("detects", []))
            if blocks:
                return ("High", "Blocks the attack", 0)
            if mitig:
                return ("High", "Limits the damage", 1)
            if det:
                return ("Medium", "Speeds detection & response", 2)
            if sid in self._RESILIENCE:
                return ("Medium", "Adds resilience / ride-through", 3)
            return ("Low", "General hardening", 4)

        recs = []
        for sid in self.safeguards:
            if sid in self.safeguards_on:
                continue
            prio, action, rank = _priority(sid)
            recs.append({"id": sid, "name": self.safeguards[sid]["name"],
                         "desc": self.safeguards[sid].get("desc", ""),
                         "priority": prio, "action": action, "_rank": rank})
        recs.sort(key=lambda r: r["_rank"])
        for r in recs:
            r.pop("_rank", None)

        meta = dict(self.report_meta)
        meta.setdefault("site", "")
        return {
            "meta": meta,
            "generated_at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime()),
            "town": self.town.get("name", "Marin"), "duration_min": self.tick,
            "worst_severity": self.worst_sev, "peak_lives_at_risk": self.peak_lives,
            "current": {"severity": d["severity"], "lives_at_risk": d["lives_at_risk"],
                        "grid_ok": d["grid_ok"], "water_ok": d["water_ok"],
                        "pop_no_power_pct": d["pop_no_power_pct"], "pop_no_water_pct": d["pop_no_water_pct"],
                        "airport_status": d["airport_status"], "notes": d["consequence_notes"]},
            "milestones": milestones, "actions": actions, "action_count": len(actions),
            "timeline": timeline, "facilities": facs,
            "safeguards_deployed": [self.safeguards[s]["name"] for s in self.safeguards_on],
            "score": s, "recommendations": recs, "comparison": comparison,
        }

    # -- serialization -------------------------------------------------------
    def snapshot(self):
        return {
            "version": "1.0.0", "tick": self.tick, "running": self.running,
            "town": self.town, "derived": self.derived, "events": self.events[-90:],
            "event_types": list(self.event_types.values()),
            "safeguards": [{**s, "deployed": s["id"] in self.safeguards_on} for s in self.safeguards.values()],
            "cyber": list(self.cyber.values()),
            "defenses": [{**d, "deployed": d["id"] in self.cyber_def_on} for d in self.defenses.values()],
            "facility_kinds": world.FACILITY_KINDS,
            "score": self.score, "scenario": self.scenario,
        }
