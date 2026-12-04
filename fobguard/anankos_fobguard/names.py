"""Custom names for lots/areas (zones) and sensors.

Dealerships call places by their own names ("Lot 3 - Used Cars", "Back lot
by service", "Key cabinet, sales office"). The config keeps short technical
keys (`zone = "lot"`); this module maps them to the names staff use, so the
status board, dashboard and alerts all speak the dealership's language.

Names can be changed from the dashboard (Settings tab) and are saved to
`names.json` next to the evidence database, overriding `[site.zone_names]`
in the config. Every change is audit-logged with who made it.
"""

from __future__ import annotations

import json
import logging
import re
import threading
from pathlib import Path

from .config import Config

log = logging.getLogger("fobguard.names")

DEFAULT_ZONE_NAMES = {
    "lot": "the lot",
    "key_storage": "the key room",
    "showroom": "the showroom",
    "service": "the service drive",
}

ZONE_HELP = {
    "key_storage": "Where keys are kept. After-hours signals here mean a possible relay attack.",
}

MAX_LEN = 48
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_MARKUP = re.compile(r"[<>]")


class NameError_(ValueError):
    pass


def clean(name: str) -> str:
    name = _MARKUP.sub("", _CONTROL.sub(" ", str(name))).strip()
    return re.sub(r"\s+", " ", name)[:MAX_LEN]


class Naming:
    def __init__(self, cfg: Config, path: str | None = None):
        self.cfg = cfg
        self.path = Path(path) if path else None
        self.zones: dict[str, str] = {}
        self.sensors: dict[str, str] = {}
        self._lock = threading.Lock()
        self._load()

    # -- keys ------------------------------------------------------------------
    def zone_keys(self) -> list[str]:
        keys = list(dict.fromkeys(m.zone for m in self.cfg.monitors))
        return keys or ["lot"]

    def sensor_keys(self) -> list[str]:
        return [m.name for m in self.cfg.monitors]

    # -- lookups ---------------------------------------------------------------
    def zone(self, key: str) -> str:
        return (self.zones.get(key) or self.cfg.site.zone_names.get(key) or DEFAULT_ZONE_NAMES.get(key)
                or key.replace("_", " ").replace("-", " "))

    def zones_text(self, keys: str | list[str]) -> str:
        """'lot, key_storage' -> 'Lot 3 - Used Cars and the key room'."""
        if isinstance(keys, str):
            keys = [k.strip() for k in keys.split(",") if k.strip()]
        return " and ".join(dict.fromkeys(self.zone(k) for k in keys))

    def sensor(self, key: str) -> str:
        if key == "drill":
            return "Drill simulator (virtual sensor)"
        return self.sensors.get(key) or key

    def mapping(self) -> dict[str, str]:
        """Effective zone names, for code that wants a plain dict."""
        return {k: self.zone(k) for k in set(self.zone_keys()) | set(self.cfg.site.zone_names) | set(self.zones)}

    # -- persistence -------------------------------------------------------------
    def _load(self) -> None:
        if not self.path or not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            self.zones = {str(k): clean(v) for k, v in data.get("zones", {}).items() if clean(v)}
            self.sensors = {str(k): clean(v) for k, v in data.get("sensors", {}).items() if clean(v)}
        except Exception as e:
            log.warning("could not read %s: %s", self.path, e)

    def _save(self) -> None:
        if not self.path:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"zones": self.zones, "sensors": self.sensors}, indent=2, ensure_ascii=False),
                       encoding="utf-8")
        tmp.replace(self.path)

    # -- editing -----------------------------------------------------------------
    def update(self, zones: dict | None = None, sensors: dict | None = None) -> list[str]:
        """Apply new names (empty string = back to default). Returns a list of
        human-readable changes. Unknown keys are rejected."""
        zones = zones or {}
        sensors = sensors or {}
        bad = [k for k in zones if k not in self.zone_keys()] + [k for k in sensors if k not in self.sensor_keys()]
        if bad:
            raise NameError_(f"unknown lot/area or sensor: {', '.join(map(str, bad))}")
        changes = []
        with self._lock:
            for store, new, kind, label in ((self.zones, zones, "Area", self.zone),
                                            (self.sensors, sensors, "Sensor", self.sensor)):
                for key, value in new.items():
                    before = label(key)
                    v = clean(value)
                    if v:
                        store[key] = v
                    else:
                        store.pop(key, None)
                    after = label(key)
                    if after != before:
                        changes.append(f'{kind} "{before}" renamed to "{after}"')
            if changes:
                self._save()
        return changes

    def to_dict(self) -> dict:
        mons = self.cfg.monitors
        return {
            "max_length": MAX_LEN,
            "zones": [{"key": z, "name": self.zone(z), "custom": z in self.zones,
                       "default": self.cfg.site.zone_names.get(z) or DEFAULT_ZONE_NAMES.get(z) or z,
                       "help": ZONE_HELP.get(z, ""),
                       "sensors": [self.sensor(m.name) for m in mons if m.zone == z]}
                      for z in self.zone_keys()],
            "sensors": [{"key": m.name, "name": self.sensor(m.name), "custom": m.name in self.sensors,
                         "zone": m.zone, "zone_name": self.zone(m.zone), "role": m.role,
                         "center_mhz": round(m.center_freq / 1e6, 3)} for m in mons],
        }
