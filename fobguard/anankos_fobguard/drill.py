"""Training drills (tabletop exercises with staff and law enforcement).

A drill plays a simulated attack through FobGuard in real time, so everyone
sees exactly what a real event looks like: the status board, the text and
call chain, "I'm on it", and the evidence package for police.

Safety rules:
  * Real sensors keep monitoring the whole time; the drill uses its own
    virtual sensor, signal processor and detectors. Its simulated jamming can
    never make a real key press look "jammed", and its codes never enter the
    real code history.
  * Drill incidents never merge with real ones, get their own case numbers
    (DRILL-YYYYMMDD), are marked "drill" (never counted as false alarms) and
    are labelled DRILL on every screen, text, call and report page.
  * A real alert always outranks a drill on the status board.
"""

from __future__ import annotations

import copy
import logging
import threading
import time

from .config import MonitorConfig
from .detectors import Baseline, DetectorSuite
from .engine import burst_to_packets, make_monitor

log = logging.getLogger("fobguard.drill")

DRILL_SENSOR = "drill"

SCENARIOS = {
    "rolljam": "Signal blocking, then a copied code played back (RollJam)",
    "replay": "A copied key code played back",
    "relay": "Relay attack on a key in the key room",
    "bruteforce": "Code scanning (guessing codes at machine speed)",
    "rollback": "Several copied codes played back in order (RollBack)",
}


class DrillError(ValueError):
    pass


class DrillRunner:
    def __init__(self, engine):
        self.engine = engine
        self.state: dict | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()

    def status(self) -> dict | None:
        s = self.state
        if s is None:
            return None
        out = {k: v for k, v in s.items() if not k.startswith("_")}
        out["running"] = self._thread is not None and self._thread.is_alive()
        out["elapsed_s"] = round(time.time() - s["started"])
        return out

    def options(self) -> dict:
        eng = self.engine
        zones = eng.names.zone_keys()
        return {"scenarios": [{"id": k, "label": v} for k, v in SCENARIOS.items()],
                "zones": [{"key": z, "name": eng.names.zone(z)} for z in zones]}

    def start(self, scenario: str, zone: str, who: str, notify: bool = True, fast: bool = True,
              after_hours: bool = True, blocking: bool = False, realtime: bool = True) -> dict:
        if scenario not in SCENARIOS:
            raise DrillError(f"unknown drill scenario {scenario!r}")
        if zone not in self.engine.names.zone_keys():
            raise DrillError(f"unknown area {zone!r}")
        if self._thread is not None and self._thread.is_alive():
            raise DrillError("A drill is already running")
        eng = self.engine
        # relay drills happen in the key room by definition
        zone = "key_storage" if scenario == "relay" and "key_storage" in eng.names.zone_keys() else zone
        cfg = copy.deepcopy(eng.cfg)
        if after_hours:
            # most attacks matter after hours; make the drill behave as if the site were closed
            cfg.site.business_hours = {d: "closed" for d in ("mon", "tue", "wed", "thu", "fri", "sat", "sun")}
            cfg.site.holidays = []
        mcfg = MonitorConfig(name=DRILL_SENSOR, source="sim", scenario=scenario, zone=zone, center_freq=315.25e6)
        self.state = {"scenario": scenario, "label": SCENARIOS[scenario], "zone": zone,
                      "zone_name": eng.names.zone(zone), "by": (who or "staff")[:60], "notify": bool(notify),
                      "fast": bool(fast), "after_hours": bool(after_hours), "started": time.time(),
                      "incident_ids": []}
        info = {"scenario": scenario, "label": SCENARIOS[scenario], "by": self.state["by"],
                "notify": bool(notify), "fast": bool(fast)}
        eng._audit("drill", f"Training drill started by {self.state['by']}: {SCENARIOS[scenario]} in "
                            f"{eng.names.zone(zone)}" + (" (texts and calls ON, marked DRILL)" if notify else
                                                          " (no texts or calls)") + ".", dict(info))
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, args=(cfg, mcfg, info, realtime), daemon=True, name="drill")
        self._thread.start()
        if blocking:
            self._thread.join()
        return self.status()

    def stop(self, who: str) -> None:
        if self._thread is not None and self._thread.is_alive():
            self._stop.set()
            self._thread.join(timeout=5)
            self.engine._audit("drill", f"Training drill stopped early by {who[:60] or 'staff'}.", {"stopped": True})

    # -- internals ---------------------------------------------------------------
    def _run(self, cfg, mcfg: MonitorConfig, info: dict, realtime: bool = True) -> None:
        from .sources import SimSource

        eng = self.engine
        dsp = make_monitor(cfg, mcfg)
        detectors = DetectorSuite(cfg, Baseline())
        src = SimSource(mcfg, start_time=time.time(), throttle=realtime)
        from types import SimpleNamespace
        st = SimpleNamespace(cfg=mcfg, dsp=dsp, recent_iq=None)
        try:
            for t0, iq in src:
                if self._stop.is_set():
                    break
                self.feed(st, detectors, t0, iq, info)
        except Exception:
            log.exception("drill failed")
        finally:
            if self.state is not None:
                self.state["finished"] = time.time()
            eng.flush()

    def feed(self, st, detectors: DetectorSuite, t0: float, iq, info: dict) -> None:
        """Run one block of drill signal through detection (shared incidents/alerts)."""
        from collections import deque

        eng = self.engine
        bursts, jams = st.dsp.process(iq, t0)
        if st.recent_iq is None:
            st.recent_iq = deque(maxlen=8)
        st.recent_iq.append((t0, iq))

        def mark(d):
            d.details["drill"] = info
            d.monitor = DRILL_SENSOR
            d.message = "DRILL: " + d.message
            return d

        with eng._lock:
            eng.now = max(eng.now, t0)
            for j in jams:
                eng._cur_burst = (st, None)
                for d in detectors.on_jam(j):
                    eng._handle_detection(mark(d))
            for b in bursts:
                eng._cur_burst = (st, b)
                for p in burst_to_packets(b, st.cfg, st.dsp.fc, st.dsp.fs, eng.cfg.detection.min_frame_symbols):
                    if eng.store:
                        eng.store.packet(p)
                    for d in detectors.on_packet(p, b.during_jam and not b.continuous):
                        eng._handle_detection(mark(d))
            eng._cur_burst = None
        for inc in eng.correlator.incidents[-5:]:
            if inc.drill and self.state is not None and inc.id not in self.state["incident_ids"]:
                self.state["incident_ids"].append(inc.id)
