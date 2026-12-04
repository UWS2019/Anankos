"""Local staff dashboard: stdlib HTTP server + Server-Sent Events."""

from __future__ import annotations

import hmac
import os
import json
import logging
import queue
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from urllib.parse import parse_qs, urlparse

from pathlib import Path

from .antenna import AntennaError
from .engine import Engine

log = logging.getLogger("fobguard.dashboard")


def _page(name: str = "dashboard.html") -> bytes:
    return resources.files("anankos_fobguard").joinpath(f"web/{name}").read_bytes()


class Dashboard:
    def __init__(self, engine: Engine, bind: str, port: int, token: str = "",
                 config_path: str | None = None):
        self.engine = engine
        self.token = token
        self.config_path = config_path
        self.state_dir = str(engine.data_dir or Path(engine.cfg.storage_path).parent)
        self._doctor_cache: tuple[float, dict] | None = None
        self.clients: list[queue.Queue] = []
        self.lock = threading.Lock()
        engine.listeners.append(self._broadcast)
        dash = self

        class Handler(BaseHTTPRequestHandler):
            server_version = "FobGuard/0.1"

            def log_message(self, fmt, *args):  # quiet
                log.debug("%s - " + fmt, self.address_string(), *args)

            def _authed(self) -> bool:
                if not dash.token:
                    return True
                q = parse_qs(urlparse(self.path).query).get("token", [""])[0]
                h = self.headers.get("Authorization", "")
                given = h[7:] if h.startswith("Bearer ") else q
                return hmac.compare_digest(given.encode(), dash.token.encode())

            def _send(self, code: int, body: bytes, ctype: str = "application/json"):
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                self.wfile.write(body)

            def _json(self, code: int, obj):
                self._send(code, json.dumps(obj, default=str).encode())

            def do_GET(self):
                path = urlparse(self.path).path
                if path in ("/", "/index.html"):
                    # the page itself is static; API calls carry the token
                    return self._send(200, _page(), "text/html; charset=utf-8")
                if path in ("/board", "/board/"):
                    return self._send(200, _page("board.html"), "text/html; charset=utf-8")
                if not self._authed():
                    return self._json(401, {"error": "unauthorized"})
                if path == "/api/status":
                    with dash.engine._lock:
                        st = dash.engine.status()
                    return self._json(200, st)
                if path == "/api/events":
                    return self._sse()
                if path == "/api/board":
                    from .plain import board
                    with dash.engine._lock:
                        return self._json(200, board(dash.engine))
                if path == "/api/names":
                    return self._json(200, dash.engine.names.to_dict())
                if path == "/api/hardware":
                    return self._json(200, dash.hardware())
                if path == "/api/doctor":
                    fresh = parse_qs(urlparse(self.path).query).get("refresh", ["0"])[0] == "1"
                    return self._json(200, dash.doctor(fresh))
                if path == "/healthz":
                    return self._json(200, {"ok": True})
                if path == "/api/notifications":
                    return self._json(200, dash.engine.notifier.public_settings())
                if path == "/api/drill":
                    return self._json(200, {"status": dash.engine.drills.status(), **dash.engine.drills.options()})
                if path == "/api/reports/months":
                    return self._json(200, dash.months())
                if path == "/api/reports/monthly":
                    from .monthly import MonthlyError, build_monthly_report
                    q = parse_qs(urlparse(self.path).query)
                    try:
                        r = build_monthly_report(dash.engine, q.get("month", [""])[0], q.get("by", ["staff"])[0][:60])
                    except MonthlyError as e:
                        return self._json(400, {"error": str(e)})
                    self.send_response(200)
                    self.send_header("Content-Type", "application/pdf")
                    self.send_header("Content-Disposition", f'attachment; filename="{r["name"]}"')
                    self.send_header("Content-Length", str(len(r["pdf"])))
                    self.send_header("X-Report-SHA256", r["sha256"])
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    self.wfile.write(r["pdf"])
                    return
                if path == "/api/history":
                    store = dash.engine.store
                    rows = store.recent_incidents(200) if store else \
                        [i.to_dict(False) for i in dash.engine.correlator.incidents[::-1]]
                    for r in rows:
                        r["zone_label"] = dash.engine.names.zones_text(r.get("zone") or "")
                    return self._json(200, {"incidents": rows, "false_alarms": dash.engine.false_alarm_stats()})
                m = re.fullmatch(r"/api/incidents/(\d+)/report", path)
                if m:
                    from .report import ReportError, build_case_package
                    q = parse_qs(urlparse(self.path).query)
                    try:
                        r = build_case_package(dash.engine, int(m.group(1)), q.get("by", ["staff"])[0][:60])
                    except ReportError as e:
                        return self._json(400, {"error": str(e)})
                    data = Path(r["zip_path"]).read_bytes()
                    self.send_response(200)
                    self.send_header("Content-Type", "application/zip")
                    self.send_header("Content-Disposition", f'attachment; filename="{r["zip_name"]}"')
                    self.send_header("Content-Length", str(len(data)))
                    self.send_header("X-Package-SHA256", r["zip_sha256"])
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    self.wfile.write(data)
                    return
                self._json(404, {"error": "not found"})

            def do_POST(self):
                if not self._authed():
                    return self._json(401, {"error": "unauthorized"})
                path = urlparse(self.path).path
                n = min(int(self.headers.get("Content-Length", 0) or 0), 10000)
                try:
                    body = json.loads(self.rfile.read(n) or b"{}")
                except json.JSONDecodeError:
                    return self._json(400, {"error": "bad json"})
                m = re.fullmatch(r"/api/incidents/(\d+)/ack", path)
                if m:
                    inc = dash.engine.acknowledge(int(m.group(1)), str(body.get("by", "staff")),
                                                  via=str(body.get("via", "dashboard"))[:30])
                    return self._json(200 if inc else 404, inc.to_dict(False) if inc else {"error": "no such incident"})
                m = re.fullmatch(r"/api/monitors/([\w.-]+)/antenna(/check|/sweep)?", path)
                if m:
                    mon, action = m.group(1), m.group(2) or ""
                    who = str(body.get("by", "staff"))[:60] or "staff"
                    try:
                        if action == "/check":
                            return self._json(200, dash.engine.antennas.assess(mon))
                        if action == "/sweep":
                            return self._json(200, dash.engine.antennas.start_sweep(
                                mon, float(body.get("dwell_s", 60)), bool(body.get("apply", True)), who))
                        return self._json(200, dash.engine.antennas.select(
                            mon, str(body.get("option", "")), who, bool(body.get("force", False))))
                    except AntennaError as e:
                        return self._json(400, {"error": str(e)})
                if path == "/api/names":
                    from .names import NameError_
                    zones, sensors = body.get("zones") or {}, body.get("sensors") or {}
                    if not isinstance(zones, dict) or not isinstance(sensors, dict):
                        return self._json(400, {"error": "zones and sensors must be objects"})
                    try:
                        changes = dash.engine.rename(zones, sensors, str(body.get("by", "staff"))[:60] or "staff")
                    except NameError_ as e:
                        return self._json(400, {"error": str(e)})
                    return self._json(200, {"changes": changes, **dash.engine.names.to_dict()})
                if path == "/api/doctor/fix":
                    ids = [str(i) for i in body.get("ids", [])][:50]
                    return self._json(200, dash.request_fix(ids, str(body.get("by", "staff"))))
                who = str(body.get("by", "staff"))[:60] or "staff"
                if path == "/api/crew":
                    try:
                        crew = dash.engine.start_crew(who, float(body.get("hours", 2)), str(body.get("note", "")))
                    except (TypeError, ValueError):
                        return self._json(400, {"error": "hours must be a number"})
                    return self._json(200, {"crew": dash.engine.crew_status() or crew})
                if path == "/api/drill/start":
                    from .drill import DrillError
                    try:
                        st = dash.engine.drills.start(str(body.get("scenario", "")), str(body.get("zone", "")), who,
                                                      notify=bool(body.get("notify", False)),
                                                      fast=bool(body.get("fast", True)),
                                                      after_hours=bool(body.get("after_hours", True)))
                    except DrillError as e:
                        return self._json(400, {"error": str(e)})
                    return self._json(200, {"status": st})
                if path == "/api/drill/stop":
                    dash.engine.drills.stop(who)
                    return self._json(200, {"status": dash.engine.drills.status()})
                if path == "/api/crew/end":
                    dash.engine.end_crew(who)
                    return self._json(200, {"crew": None})
                m = re.fullmatch(r"/api/incidents/(\d+)/verdict", path)
                if m:
                    try:
                        inc = dash.engine.set_verdict(int(m.group(1)), str(body.get("verdict", "")), who)
                    except ValueError as e:
                        return self._json(400, {"error": str(e)})
                    return self._json(200 if inc else 404, inc.to_dict(False) if inc else {"error": "no such incident"})
                if path == "/api/notifications":
                    from .notify import NotifyError
                    try:
                        return self._json(200, dash.engine.notifier.update(body.get("settings") or {}, who))
                    except (NotifyError, ValueError, KeyError, TypeError) as e:
                        return self._json(400, {"error": str(e)})
                if path == "/api/notifications/test":
                    from .notify import NotifyError
                    try:
                        msg = dash.engine.notifier.send_test("call" if body.get("kind") == "call" else "sms", who)
                    except NotifyError as e:
                        return self._json(400, {"error": str(e)})
                    return self._json(200, {"message": msg})
                self._json(404, {"error": "not found"})

            def _sse(self):
                q: queue.Queue = queue.Queue(maxsize=500)
                with dash.lock:
                    dash.clients.append(q)
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                try:
                    while True:
                        try:
                            kind, data = q.get(timeout=15)
                            msg = f"event: {kind}\ndata: {json.dumps(data, default=str)}\n\n"
                        except queue.Empty:
                            msg = ": keepalive\n\n"
                        self.wfile.write(msg.encode())
                        self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError, OSError):
                    pass
                finally:
                    with dash.lock:
                        if q in dash.clients:
                            dash.clients.remove(q)

        self.httpd = ThreadingHTTPServer((bind, port), Handler)
        self.httpd.daemon_threads = True

    # -- hardware / system --------------------------------------------------
    def hardware(self) -> dict:
        from .hardware import detect_devices

        eng = self.engine
        mons = {}
        for name in eng.monitors:
            mons[name] = {"options": eng.antennas.options(name), **eng.antennas.snapshot(name),
                          "check": eng.antennas.assess(name)}
        return {"devices": [d.to_dict() for d in detect_devices()], "monitors": mons}

    def doctor(self, fresh: bool = False) -> dict:
        from .doctor import Doctor, helper_installed, read_result

        now = time.time()
        if fresh or self._doctor_cache is None or now - self._doctor_cache[0] > 60:
            doc = Doctor(self.engine.cfg)
            self._doctor_cache = (now, {"package_manager": doc.pm.key or None,
                                        "checks": [c.to_dict() for c in doc.checks()]})
        return {**self._doctor_cache[1], "helper": helper_installed(), "last_fix": read_result(self.state_dir),
                "checked_at": self._doctor_cache[0]}

    def months(self) -> dict:
        """Months that can be reported on: from the first recorded data to now."""
        import datetime as dt
        eng = self.engine
        tz = eng.cfg.site.tz()
        first = time.time()
        if eng.store:
            rows = eng.store._rows("SELECT MIN(t) AS t FROM heartbeats UNION ALL SELECT MIN(opened) FROM incidents")
            first = min([r["t"] for r in rows if r["t"]] + [first])
        d = dt.datetime.fromtimestamp(first, tz).replace(day=1)
        end = dt.datetime.fromtimestamp(time.time(), tz)
        months = []
        while (d.year, d.month) <= (end.year, end.month):
            months.append({"id": d.strftime("%Y-%m"), "label": d.strftime("%B %Y")})
            d = (d + dt.timedelta(days=32)).replace(day=1)
        saved = sorted(p.name for p in (eng.data_dir / "reports" / "monthly").glob("*.pdf")) \
            if eng.data_dir and (eng.data_dir / "reports" / "monthly").is_dir() else []
        return {"months": months[::-1][:24], "saved": saved}

    def request_fix(self, ids: list[str], who: str) -> dict:
        from .doctor import helper_installed, write_request

        cfg_arg = f" -c {self.config_path}" if self.config_path else ""
        if not helper_installed():
            cmd = (f"fobguard doctor --fix{cfg_arg}  (in an Administrator PowerShell)" if os.name == "nt"
                   else f"sudo fobguard doctor --fix{cfg_arg}")
            return {"queued": False, "command": cmd,
                    "message": "The installer's root helper is not set up on this machine. "
                               "Run the command shown on the FobGuard computer."}
        write_request(self.state_dir, ids, who)
        self._doctor_cache = None
        log.warning("system fix requested by %s: %s", who, ids)
        return {"queued": True, "message": "Install started by the system helper. This can take a few minutes."}

    def _broadcast(self, kind: str, data: dict) -> None:
        with self.lock:
            for q in self.clients:
                try:
                    q.put_nowait((kind, data))
                except queue.Full:
                    pass

    def start(self) -> threading.Thread:
        t = threading.Thread(target=self.httpd.serve_forever, daemon=True, name="dashboard")
        t.start()
        host, port = self.httpd.server_address[:2]
        log.info("dashboard on http://%s:%s/", host, port)
        return t

    def stop(self) -> None:
        self.httpd.shutdown()
