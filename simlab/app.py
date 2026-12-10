"""CDCI-ST Simulation Lab — front door.

Pure Python standard library (http.server). No third-party packages, so the
lab runs on any Python 3.8+ with nothing to install: no pip, no virtual
environment, no internet. Live updates are delivered by the dashboard polling
/api/state rather than a WebSocket.
"""
from __future__ import annotations

import json
import mimetypes
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from .engine import SimEngine
from . import scenario_nl
from . import world
from .report import render_html

WEB = Path(__file__).parent.parent / "web"
DATA = Path(__file__).parent / "data"
TICK_SECONDS = float(os.environ.get("ANANKOS_TICK_SECONDS", "0.8"))
NL_AI = os.environ.get("ANANKOS_NL_AI", "1") != "0"

engine = SimEngine()
_lock = threading.Lock()  # serialize engine access across request threads + ticker


def _tick_loop():
    """Advance the simulation on a fixed cadence while it is running."""
    while True:
        time.sleep(TICK_SECONDS)
        with _lock:
            if engine.running:
                try:
                    engine.step()
                except Exception:
                    pass


class Handler(BaseHTTPRequestHandler):
    server_version = "CDCI-ST/2.0"
    protocol_version = "HTTP/1.1"

    # keep the console quiet but readable
    def log_message(self, fmt, *args):
        pass

    # --- helpers ------------------------------------------------------------
    def _write(self, data: bytes, code: int = 200, ctype: str = "application/json"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _json(self, obj, code: int = 200):
        self._write(json.dumps(obj).encode("utf-8"), code, "application/json")

    def _html(self, text: str, code: int = 200):
        self._write(text.encode("utf-8"), code, "text/html; charset=utf-8")

    def _file(self, path: Path):
        if not path.is_file():
            return self._json({"error": "not found"}, 404)
        ctype = mimetypes.guess_type(str(path))[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
            ctype += "; charset=utf-8"
        self._write(path.read_bytes(), 200, ctype)

    def _static(self, rel: str):
        # serve from web/ only, with no path traversal
        target = (WEB / rel).resolve()
        if WEB.resolve() not in target.parents and target != WEB.resolve():
            return self._json({"error": "forbidden"}, 403)
        self._file(target)

    def _body(self) -> dict:
        try:
            n = int(self.headers.get("Content-Length") or 0)
            if n <= 0:
                return {}
            raw = self.rfile.read(n)
            return json.loads(raw.decode("utf-8")) if raw else {}
        except Exception:
            return {}

    # --- routing ------------------------------------------------------------
    def do_GET(self):
        path = urlparse(self.path).path
        try:
            if path == "/":
                return self._file(WEB / "index.html")
            if path == "/builder.html":
                return self._file(WEB / "builder.html")
            if path.startswith("/static/"):
                return self._static(path[len("/static/"):])

            if path == "/api/state":
                with _lock:
                    return self._json(engine.snapshot())
            if path == "/api/scenario/presets":
                return self._json(json.loads((DATA / "scenarios.json").read_text()))
            if path == "/api/report/meta":
                with _lock:
                    return self._json(engine.report_meta)
            if path == "/api/report":
                with _lock:
                    return self._json(engine.build_report())
            if path == "/api/report.html":
                with _lock:
                    return self._html(render_html(engine.build_report()))
            if path == "/api/catalog":
                return self._json({"facility_kinds": world.FACILITY_KINDS})
            if path == "/api/site":
                with _lock:
                    return self._json(engine.town)

            return self._json({"error": "not found", "path": path}, 404)
        except Exception as e:  # never crash the handler
            return self._json({"ok": False, "error": str(e)}, 500)

    def do_POST(self):
        path = urlparse(self.path).path
        body = self._body()
        try:
            if path.startswith("/api/sim/"):
                action = path.rsplit("/", 1)[-1]
                with _lock:
                    if action == "start":
                        engine.running = True
                        engine._log("operator", "SIM", "Simulation started.", "info")
                    elif action == "pause":
                        engine.running = False
                        engine._log("operator", "SIM", "Simulation paused.", "info")
                    elif action == "reset":
                        engine.reset()
                    else:
                        return self._json({"ok": False, "error": "unknown action"}, 400)
                    return self._json({"ok": True, "running": engine.running})

            if path == "/api/event":
                with _lock:
                    return self._json(engine.apply_event(body.get("event"), body.get("target")))
            if path == "/api/safeguard":
                with _lock:
                    return self._json(engine.deploy_safeguard(body.get("id"), bool(body.get("deployed"))))
            if path == "/api/cyber":
                with _lock:
                    return self._json(engine.apply_cyber(body.get("technique"), body.get("facility")))
            if path == "/api/cyber_defense":
                with _lock:
                    return self._json(engine.deploy_cyber_defense(body.get("id"), bool(body.get("deployed"))))
            if path == "/api/restore":
                with _lock:
                    return self._json(engine.restore_all())

            if path == "/api/scenario/nl":
                text = (body.get("text") or "").strip()
                if not text:
                    return self._json({"ok": False, "error": "describe a scenario first"}, 400)
                use_ai = NL_AI and body.get("use_ai", True)
                scn = scenario_nl.compile(text, use_ai=use_ai)
                with _lock:
                    res = engine.load_scenario(scn)
                return self._json({"ok": True, **res,
                                   "safeguards": scn.get("safeguards", []),
                                   "steps_detail": scn.get("steps", [])})

            if path == "/api/scenario/compare":
                text = (body.get("text") or "").strip()
                if not text:
                    return self._json({"ok": False, "error": "describe a scenario first"}, 400)
                use_ai = NL_AI and body.get("use_ai", True)
                scn = scenario_nl.compile(text, use_ai=use_ai)
                with _lock:
                    return self._json({"ok": True, **engine.compare_scenario(scn)})

            if path == "/api/report/meta":
                with _lock:
                    return self._json(engine.set_report_meta(body))

            if path == "/api/build":
                town = {"name": body.get("name", "Custom"),
                        "facilities": body.get("facilities") or {},
                        "links": body.get("links") or []}
                if not town["facilities"]:
                    return self._json({"ok": False, "error": "no facilities"}, 400)
                for f in town["facilities"].values():
                    f.setdefault("condition", 1.0)
                    f.setdefault("repair_min", 0.0)
                    f.setdefault("params", {})
                    f.setdefault("flags", {})
                with _lock:
                    engine.load_town(town, msg=f"Town '{town['name']}' built and loaded.")
                return self._json({"ok": True, "facilities": list(town["facilities"])})

            return self._json({"error": "not found", "path": path}, 404)
        except Exception as e:  # never crash the handler
            return self._json({"ok": False, "error": str(e)}, 500)


def make_server(host: str, port: int) -> ThreadingHTTPServer:
    httpd = ThreadingHTTPServer((host, port), Handler)
    httpd.daemon_threads = True
    t = threading.Thread(target=_tick_loop, daemon=True)
    t.start()
    return httpd
