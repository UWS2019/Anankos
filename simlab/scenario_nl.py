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
    (r"substation|switchyard|switchgear|transformer", "sub"),
    (r"power plant|power station|generation|generating", "gen"),
    (r"water treatment|treatment plant", "tx"),
    (r"pump(ing)?( station)?|lift station", "pump"),
    (r"fuel|depot|terminal|tank farm|refinery", "fuel"),
    (r"hospital|medical cent|\bicu\b|\ber\b", "hosp"),
    (r"government|city hall|civic|municipal", "govt"),
    (r"airport|airfield|runway|\batc\b", "apt"),
    (r"telecom|carrier|\bisp\b|cell tower|fiber hub|central office", "tel"),
]

# linear buried assets and the ways they get damaged (matched in either order,
# e.g. "cut the water main" OR "water pipe was cut")
_ASSET = r"(?:water |gas |fuel |power |fiber |comms? )?(?:main|line|cable|feeder|pipe|pipeline|conduit|duct|fiber)"
_BREAK = r"(?:cut|sever|damag|ruptur|rupture|broke|broken|break|breach|struck|hit|dug|nick|snapp|punctur|sliced?)"

EVENT_WORDS = {
    "vehicle": r"vehicle|\bcar\b|truck|collision|crash(ed|es)?|ram(med|s|ming)?|drove into|slam(med|s)? into|plow(ed)? into",
    "digin":   (r"dig[- ]?in|excavat|backhoe|\bboring\b|\bauger\b|trench|construction|"
                r"dug up|cable cut|"
                + _BREAK + r"\w*\b.{0,30}\b" + _ASSET + r"|"      # verb ... asset  ("cut the water main")
                + _ASSET + r"\b.{0,30}\b" + _BREAK + r"|"          # asset ... verb  ("water pipe was cut")
                + r"\bwater main\b"),
    "drone":   r"drone|\buas\b|\buav\b|quadcopter|aerial strike|loitering munition",
    "theft":   r"theft|thie(f|ves)|stole|stolen|copper|vandal|sabot|gunfire|shot up|shoot(ing)? up|tamper|siphon",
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


# links that exist in the default town, by (src,dst)
VALID_LINKS = {("gen", "sub"), ("sub", "tx"), ("sub", "pump"), ("sub", "fuel"),
               ("sub", "hosp"), ("sub", "govt"), ("sub", "apt"), ("sub", "tel"),
               ("tx", "pump"), ("pump", "hosp"), ("pump", "govt"), ("fuel", "hosp"), ("tel", "apt")}


def _digin_target(t, facs, pos):
    fid = _nearest_fac(pos, facs, None)
    if re.search(r"\bfuel\b|refuel|diesel|jet fuel", t):
        return "fuel>hosp"
    if re.search(r"water|\bpipe\b|pipeline|\bmain\b|pump|treatment|sewer|potable", t):
        tgt = fid if fid in ("hosp", "govt") else "hosp"
        return f"pump>{tgt}"
    if re.search(r"fiber|telecom|comms?|internet|data|carrier", t):
        return "tel>apt"
    if fid and ("sub", fid) in VALID_LINKS:
        return f"sub>{fid}"
    return "sub>hosp"


# human-readable name for the severed asset, by link source
_ASSET_NAME = {"pump": "water main", "tx": "water main", "fuel": "fuel line",
               "tel": "fiber line", "sub": "power feeder", "gen": "power feeder"}


def compile_scenario(text):
    t = text.lower()
    facs = _facilities_in(t)
    NAMES = {f["id"]: f["name"] for f in json.loads(__import__("pathlib").Path(
        __file__).with_name("data").joinpath("site_cdci.json").read_text(encoding="utf-8"))["facilities"].values()}

    safeguards = [sid for sid, pat in SAFEGUARD_WORDS.items() if re.search(pat, t)]

    found = []  # (pos, op, payload)
    for etype, pat in EVENT_WORDS.items():
        m = re.search(pat, t)
        if m:
            found.append((m.start(), "event", etype))
    for tech, pat in CYBER_WORDS.items():
        m = re.search(pat, t)
        if m:
            found.append((m.start(), "cyber", tech))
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
                target = _digin_target(t, facs, pos)
                src, dst = target.split(">")
                asset = _ASSET_NAME.get(src, "feeder line")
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
