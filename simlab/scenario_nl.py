"""Natural-language scenario compiler for CDCI-ST.

Turns plain English ("a truck rams the substation and a construction crew cuts
the water main to the hospital") into an ordered list of physical events (and
optional cyber actions / safeguards) the engine auto-plays on the map.

On-device deterministic parser by default (offline, no key); optional AI path
when an Anthropic API key is configured.
"""
from __future__ import annotations

import json
import os
import re
import urllib.request

KIND_ID = {"power_gen": "gen", "substation": "sub", "water_treatment": "tx",
           "water_pumping": "pump", "fuel_depot": "fuel", "hospital": "hosp",
           "government": "govt", "airport": "apt", "telecom": "tel"}

FAC_WORDS = [
    (r"substation|switchyard|switchgear|transformer|distribution station", "sub"),
    (r"power ?plant|powerplant|power station|generating station|generation plant|generating", "gen"),
    (r"water treatment|treatment plant|filtration plant|water plant|\bwtp\b|potable water plant", "tx"),
    (r"pump(ing)?( station)?|lift station|booster station|water tower|reservoir", "pump"),
    (r"fuel|depot|tank farm|refinery|petroleum|fuel storage", "fuel"),
    (r"hospital|medical cent|trauma cent|clinic|emergency department|\bicu\b|\ber\b", "hosp"),
    (r"government|city hall|civic|municipal|town hall|county seat|capitol|statehouse|\beoc\b|emergency operations", "govt"),
    (r"airport|airfield|air field|aerodrome|runway|\batc\b", "apt"),
    (r"telecom|carrier|\bisp\b|cell tower|fiber hub|central office|data cent|comms? hub|network hub|\bpsap\b|911 cent", "tel"),
]

# linear buried assets and the ways they get damaged (matched in either order,
# e.g. "cut the water main" OR "water pipe was cut")
_ASSET = r"(?:water |gas |fuel |power |fiber |comms? )?(?:main|line|cable|feeder|pipe|pipeline|conduit|duct|fiber)"
_BREAK = r"(?:cut|sever|damag|ruptur|rupture|broke|broken|break|breach|struck|hit|dug|nick|snapp|punctur|sliced?)"

EVENT_WORDS = {
    "vehicle": (r"vehicle|\bcar\b|truck|lorry|\bvan\b|\bsemi\b|tanker|\bvbied\b|vehicle[- ]borne|"
                r"collision|crash(ed|es)?|ram(med|s|ming)?|drove into|driven into|slam(med|s)? into|"
                r"smash(ed)? into|plow(ed)? into"),
    "digin":   (r"dig[- ]?in|excavat|backhoe|\bboring\b|\bauger\b|trench|construction|"
                r"dug up|cable cut|"
                + _BREAK + r"\w*\b.{0,30}\b" + _ASSET + r"|"      # verb ... asset  ("cut the water main")
                + _ASSET + r"\b.{0,30}\b" + _BREAK + r"|"          # asset ... verb  ("water pipe was cut")
                + r"\bwater main\b"),
    "drone":   (r"drone|\buas\b|\buav\b|\bfpv\b|quadcopter|octocopter|aerial (strike|attack)|"
                r"loitering munition|drone (swarm|strike)"),
    "theft":   (r"theft|thie(f|ves)|stole|stolen|copper|vandal|sabot|gunfire|shot up|shoot(ing)? up|"
                r"tamper|siphon|burglar|loot(ed|ing)?|metal theft|arson|incendiary|molotov"),
}

CYBER_WORDS = {
    "T1486": r"ransomware|encrypt(ed|s)? (the )?(system|network|files)",
    "T0814": r"ddos|denial[- ]of[- ]service|flood(ed|s|ing)? (the )?network",
    "T0816": r"force(d)? (a )?(restart|shutdown|reboot)|shut (it|them|the system) down",
    "T1190": r"exploit(ed|s)? (an? )?(public|internet|exposed)|breach(ed)? (an? )?exposed",
}
CYBER_GENERIC = r"cyber|hack(ed|ers?)?|malware|intrusion"

SAFEGUARD_WORDS = {
    "bollards": r"bollard|barrier|crash[- ]rated|berm",
    "markout": r"markout|811|conduit|encase",
    "counter_uas": r"counter[- ]?uas|counter[- ]?drone|airspace (watch|monitor)",
    "fencing_cctv": r"fenc|cctv|camera|lighting|intrusion detection",
    "standoff": r"standoff|ballistic|hardened? (wall|transformer)",
    "backup_power": r"backup power|back[- ]?up generator|gensets?|fuel reserve",
    "redundant_feed": r"redundant (feed|line|feeder)|second(ary)? feed|dual feed",
    "rapid_response": r"rapid response|mutual aid|pre[- ]staged crew|quick restoration",
}


def _title(text):
    s = re.sub(r"\s+", " ", text).strip()
    return (s[:60] + "…") if len(s) > 62 else (s or "Scenario")


def _facilities_in(t):
    """Ordered list of (pos, fid) facility mentions."""
    hits = []
    for pat, fid in FAC_WORDS:
        for m in re.finditer(pat, t):
            hits.append((m.start(), fid))
    hits.sort()
    return hits


def _nearest_fac(pos, facs, default):
    if not facs:
        return default
    after = [h for h in facs if h[0] >= pos]
    if after:  # the target usually follows the verb ("rams the substation")
        return min(after, key=lambda h: h[0] - pos)[1]
    return min(facs, key=lambda h: abs(h[0] - pos))[1]


def _cluster_starts(starts, window=35):
    """Collapse match positions that belong to the same action.

    An OR-pattern can match twice inside one phrase ("truck" and "rams" both
    hit the vehicle pattern), so we keep one start per cluster. Positions far
    apart ("drone ... substation AND drone ... airport") stay separate, which
    is how multiple distinct events in one scenario are detected.
    """
    out = []
    for s in sorted(set(starts)):
        if out and s - out[-1] <= window:
            continue
        out.append(s)
    return out


# which utility is being cut, inferred from the asset/resource words used.
# Ordered: a more specific resource word wins over a bare one.
_RES_WORDS = [
    ("fuel",  r"\bfuel\b|refuel|diesel|jet ?fuel|petroleum|gasoline|gas line|gas main"),
    ("water", r"\bwater\b|water ?main|\bpipe\b|pipeline|\bsewer\b|potable|aqueduct|\bhydrant\b|\bmain\b"),
    ("comms", r"fiber|fibre|telecom|communicat|\bcomms?\b|internet|data ?line|data ?cable|carrier|phone ?line"),
    ("power", r"power ?line|power ?feeder|power ?cable|\bfeeder\b|electric(al|ity)?|\bgrid\b|transmission|high[- ]?voltage|\bhv\b"),
]
# utility -> the hub facility that distributes it in the reference town
_RES_SRC = {"water": "pump", "fuel": "fuel", "comms": "tel", "power": "sub"}
# human-readable name for the severed line, by resource
_ASSET_NAME = {"water": "water main", "fuel": "fuel line",
               "comms": "fiber line", "power": "power feeder"}
# if nothing is named, a resource's typical downstream target
_RES_DEFAULT_DST = {"water": "hosp", "fuel": "hosp", "comms": "apt", "power": "hosp"}


def _resource_of(t):
    for res, pat in _RES_WORDS:
        if re.search(pat, t):
            return res
    return None


def _digin_target(links, facs, pos, t):
    """Resolve a dig-in to the exact (src>dst) supply line named in the text.

    The destination is the facility actually named; the resource is the one
    whose words appear. We then pick the real link of that resource that feeds
    the named facility, so "water main break to the power plant" cuts the water
    line to the power plant — not a defaulted line to the hospital.
    """
    # read the resource from the words around THIS dig-in, not the whole
    # scenario — otherwise an earlier clause ("fuel depot ... ; sever fiber to
    # the airport") would steal the resource from a later one.
    local = t[max(0, pos - 12):pos + 60]
    res = _resource_of(local)
    hub = _RES_SRC.get(res) if res else None
    # the target is the named facility, but never the utility's own hub
    cands = [h for h in facs if not (hub and h[1] == hub)]
    dst = _nearest_fac(pos, cands, None) or _nearest_fac(pos, facs, None)

    if dst is None:  # nothing named -> resource-appropriate default
        r = res or "power"
        return f"{_RES_SRC[r]}>{_RES_DEFAULT_DST[r]}", r

    # what actually feeds this facility, resource -> source
    feeds = {ln["resource"]: ln["src"] for ln in links if ln["dst"] == dst}
    # prefer the named resource; otherwise fall back through the facility's real feeds
    order = ([res] if res else []) + [r for r in ("power", "water", "fuel", "comms")
                                      if r != res]
    for r in order:
        if r in feeds:
            return f"{feeds[r]}>{dst}", r
    # resource named but no such line exists to this facility: emit it anyway
    # against its hub (apply_event will no-op if the link truly doesn't exist)
    r = res or "power"
    return f"{_RES_SRC[r]}>{dst}", r


def compile_scenario(text):
    t = text.lower()
    facs = _facilities_in(t)
    _town = json.loads(__import__("pathlib").Path(__file__).with_name("data")
                       .joinpath("site_cdci.json").read_text(encoding="utf-8"))
    NAMES = {f["id"]: f["name"] for f in _town["facilities"].values()}
    LINKS = _town["links"]

    safeguards = [sid for sid, pat in SAFEGUARD_WORDS.items() if re.search(pat, t)]

    found = []  # (pos, op, payload) — multiple of each type, in order
    for etype, pat in EVENT_WORDS.items():
        for p in _cluster_starts(m.start() for m in re.finditer(pat, t)):
            found.append((p, "event", etype))
    for tech, pat in CYBER_WORDS.items():
        for p in _cluster_starts(m.start() for m in re.finditer(pat, t)):
            found.append((p, "cyber", tech))
    if not any(o == "cyber" for _, o, _ in found):
        m = re.search(CYBER_GENERIC, t)
        if m:
            found.append((m.start(), "cyber", "T1486"))
    found.sort(key=lambda x: x[0])

    steps = []
    for pos, op, payload in found:
        if op == "event":
            et = payload
            if et == "digin":
                target, res = _digin_target(LINKS, facs, pos, t)
                src, dst = target.split(">")
                asset = _ASSET_NAME.get(res, "feeder line")
                steps.append({"op": "event", "event": "digin", "target": target,
                              "text": f"Construction crew severs the {asset} to {NAMES.get(dst, dst)}."})
            else:
                default = "sub"
                fid = _nearest_fac(pos, facs, default)
                nm = NAMES.get(fid, fid)
                verb = {"vehicle": "A vehicle is driven into", "drone": "A drone strikes",
                        "theft": "Theft and vandalism hit"}[et]
                steps.append({"op": "event", "event": et, "target": fid, "text": f"{verb} {nm}."})
        else:  # cyber
            fid = _nearest_fac(pos, facs, "sub")
            steps.append({"op": "cyber", "technique": payload, "facility": fid,
                          "text": f"Cyber intrusion against {NAMES.get(fid, fid)}."})

    if not steps:
        steps = [{"op": "event", "event": "vehicle", "target": "sub",
                  "text": "A vehicle is driven into the substation, collapsing the grid."}]

    return {"title": _title(text), "narrative": text.strip(), "source": "on-device",
            "safeguards": safeguards, "steps": steps}


# --- optional AI path -------------------------------------------------------
SCHEMA_HINT = """Convert a plain-English physical/critical-infrastructure scenario into JSON for a simulator.
Return ONLY: {"title":str,"safeguards":[str],"steps":[{"op":"event","event":str,"target":str,"text":str}|{"op":"cyber","technique":str,"facility":str,"text":str}]}.
Facilities (ids): gen(power plant), sub(substation), tx(water treatment), pump(water pumping), fuel(fuel depot), hosp(hospital), govt(government), apt(airport), tel(telecom).
Physical events: vehicle, drone, theft (target = a facility id); digin (target = "src>dst" link, e.g. "fuel>hosp","sub>hosp","pump>hosp","tx>pump").
Cyber techniques (op cyber, facility = id): T1486 ransomware, T0816 restart/shutdown, T0831 manipulation, T0814 DoS, T1190 exploit, T0880 loss of safety.
Safeguards: bollards, markout, counter_uas, fencing_cctv, standoff, backup_power, redundant_feed, rapid_response.
Order steps as the scenario unfolds; each text is one short narration sentence."""


def compile_with_ai(text, timeout=20):
    key = os.environ.get("ANANKOS_API_KEY") or os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        return None
    try:
        body = json.dumps({"model": os.environ.get("ANANKOS_NL_MODEL", "claude-sonnet-4-5"),
                           "max_tokens": 1500, "system": SCHEMA_HINT,
                           "messages": [{"role": "user", "content": text}]}).encode()
        req = urllib.request.Request("https://api.anthropic.com/v1/messages", data=body,
                                     headers={"content-type": "application/json", "x-api-key": key,
                                              "anthropic-version": "2023-06-01"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read())
        raw = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
        scn = json.loads(raw[raw.find("{"): raw.rfind("}") + 1])
        if not isinstance(scn, dict):
            return None
        # Don't trust the model's structure — keep only well-formed steps with
        # bounded string fields (defense in depth against a bad/compromised reply).
        steps = []
        for s in scn.get("steps", []) if isinstance(scn.get("steps"), list) else []:
            if not isinstance(s, dict):
                continue
            clean = {}
            for k, v in s.items():
                if isinstance(v, str):
                    clean[k] = v[:200]
                elif isinstance(v, (int, float, bool)):
                    clean[k] = v
            if clean:
                steps.append(clean)
        if not steps:
            return None
        scn["steps"] = steps[:40]
        sgs = scn.get("safeguards", [])
        scn["safeguards"] = [x[:60] for x in sgs if isinstance(x, str)][:20] if isinstance(sgs, list) else []
        scn["title"] = _title(text)
        scn["narrative"] = text.strip()
        scn["source"] = "ai"
        return scn
    except Exception:
        return None


def compile(text, use_ai=True):
    if use_ai:
        scn = compile_with_ai(text)
        if scn:
            return scn
    return compile_scenario(text)
