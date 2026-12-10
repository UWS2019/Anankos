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
import sys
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
MAX_BODY = 512 * 1024          # cap request bodies (DoS guard)
MAX_FACILITIES = 200           # cap built-town size (DoS guard)
MAX_LINKS = 1000

engine = SimEngine()
_lock = threading.Lock()  # serialize engine access across request threads + ticker


def _s(v):
    """Only let strings through as id/name params (avoids unhashable-type crashes)."""
    return v if isinstance(v, str) else None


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
    timeout = 30  # drop slow/stalled connections (slowloris guard)

    # keep the console quiet but readable
    def log_message(self, fmt, *args):
        pass

    def _host_ok(self) -> bool:
        """Reject cross-origin DNS-rebinding: the Host must be an IP literal or a
        loopback name, never an attacker-controlled domain pointed at this box."""
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]").lower()
        if not host or host in ("localhost",):
            return True
        import ipaddress
        try:
            ipaddress.ip_address(host)   # bare IPv4/IPv6 (incl. 127.0.0.1, LAN, Tailscale)
            return True
        except ValueError:
            return False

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

    def _body(self):
        """Return a parsed dict, or an int HTTP error code to send instead."""
        if self.headers.get("Transfer-Encoding"):
            return 400  # we only support Content-Length bodies; reject TE (smuggling guard)
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return 400
        if n < 0:
            return 400
        if n > MAX_BODY:
            return 413
        if n == 0:
            return {}
        try:
            raw = self.rfile.read(n)
            return json.loads(raw.decode("utf-8")) if raw else {}
        except Exception:
            return 400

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
                return self._json(json.loads((DATA / "scenarios.json").read_text(encoding="utf-8")))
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

            return self._json({"error": "not found"}, 404)
        except Exception as e:  # never crash the handler; don't leak internals
            sys.stderr.write(f"[error] GET {path}: {e!r}\n")
            return self._json({"ok": False, "error": "internal error"}, 500)

    def do_POST(self):
        path = urlparse(self.path).path
        if not self._host_ok():
            return self._json({"ok": False, "error": "forbidden"}, 403)
        body = self._body()
        if isinstance(body, int):          # _body returned an HTTP error code
            return self._json({"ok": False, "error": "bad request"}, body)
        if not isinstance(body, dict):
            return self._json({"ok": False, "error": "bad request"}, 400)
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
                    return self._json(engine.apply_event(_s(body.get("event")), _s(body.get("target"))))
            if path == "/api/safeguard":
                with _lock:
                    return self._json(engine.deploy_safeguard(_s(body.get("id")), bool(body.get("deployed"))))
            if path == "/api/cyber":
                with _lock:
                    return self._json(engine.apply_cyber(_s(body.get("technique")), _s(body.get("facility"))))
            if path == "/api/cyber_defense":
                with _lock:
                    return self._json(engine.deploy_cyber_defense(_s(body.get("id")), bool(body.get("deployed"))))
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
                return self._build_town(body)

            return self._json({"error": "not found"}, 404)
        except Exception as e:  # never crash the handler; don't leak internals
            sys.stderr.write(f"[error] POST {path}: {e!r}\n")
            return self._json({"ok": False, "error": "internal error"}, 500)

    def _build_town(self, body):
        """Validate a client-supplied town before loading it, so a malformed
        payload cannot crash the handler or poison the shared engine state."""
        name = body.get("name") if isinstance(body.get("name"), str) else "Custom"
        facilities = body.get("facilities")
        links = body.get("links") or []
        if not isinstance(facilities, dict) or not facilities:
            return self._json({"ok": False, "error": "facilities must be a non-empty object"}, 400)
        if not isinstance(links, list):
            return self._json({"ok": False, "error": "links must be a list"}, 400)
        if len(facilities) > MAX_FACILITIES or len(links) > MAX_LINKS:
            return self._json({"ok": False, "error": "town too large"}, 400)
        clean_f = {}
        for fid, f in facilities.items():
            if not isinstance(fid, str) or not isinstance(f, dict):
                return self._json({"ok": False, "error": "malformed facility"}, 400)
            if f.get("kind") not in world.FACILITY_KINDS:
                return self._json({"ok": False, "error": "unknown facility kind"}, 400)
            nf = dict(f)
            nf["id"] = fid  # the map key is the authoritative id (solve needs f["id"])
            nf.setdefault("condition", 1.0)
            nf.setdefault("repair_min", 0.0)
            nf.setdefault("map", {"x": 160, "y": 150})
            nf["params"] = nf.get("params") if isinstance(nf.get("params"), dict) else {}
            nf["flags"] = nf.get("flags") if isinstance(nf.get("flags"), dict) else {}
            clean_f[fid] = nf
        clean_l = []
        for ln in links:
            if (not isinstance(ln, dict) or not isinstance(ln.get("src"), str)
                    or not isinstance(ln.get("dst"), str)
                    or ln["src"] not in clean_f or ln["dst"] not in clean_f):
                return self._json({"ok": False, "error": "malformed link"}, 400)
            clean_l.append(ln)
        town = {"name": name[:80], "facilities": clean_f, "links": clean_l}
        # Dry-run the cascade solver on the candidate town BEFORE touching the
        # live engine — a town that cannot be simulated is rejected here and can
        # never crash the handler or poison shared state for other clients.
        try:
            world.solve(town, set())
        except Exception as e:
            sys.stderr.write(f"[build] rejected un-simulatable town: {e!r}\n")
            return self._json({"ok": False, "error": "town could not be simulated"}, 400)
        with _lock:
            engine.load_town(town, msg=f"Town '{town['name']}' built and loaded.")
        return self._json({"ok": True, "facilities": list(clean_f)})


def make_server(host: str, port: int) -> ThreadingHTTPServer:
    httpd = ThreadingHTTPServer((host, port), Handler)
    httpd.daemon_threads = True
    t = threading.Thread(target=_tick_loop, daemon=True)
    t.start()
    return httpd
