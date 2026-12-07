"""CDCI-ST Simulation Lab — FastAPI front door: REST + WebSocket + static UI."""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

from .engine import SimEngine
from . import scenario_nl
from . import world
from .report import render_html

WEB = Path(__file__).parent.parent / "web"
DATA = Path(__file__).parent / "data"

app = FastAPI(title="CDCI-ST Simulation Lab", version="1.0.0")
engine = SimEngine()
TICK_SECONDS = float(os.environ.get("ANANKOS_TICK_SECONDS", "1.0"))
NL_AI = os.environ.get("ANANKOS_NL_AI", "1") != "0"


class Hub:
    def __init__(self):
        self.clients: set[WebSocket] = set()

    async def join(self, ws):
        await ws.accept(); self.clients.add(ws)

    def leave(self, ws):
        self.clients.discard(ws)

    async def broadcast(self, payload):
        for ws in list(self.clients):
            try:
                await ws.send_json(payload)
            except Exception:
                self.leave(ws)


hub = Hub()


@app.on_event("startup")
async def _startup():
    asyncio.create_task(_loop())


async def _loop():
    while True:
        await asyncio.sleep(TICK_SECONDS)
        if engine.running:
            engine.step()
            await hub.broadcast(engine.snapshot())


async def _bcast():
    await hub.broadcast(engine.snapshot())


# --- REST -------------------------------------------------------------------
@app.get("/api/state")
def state():
    return engine.snapshot()


@app.post("/api/sim/{action}")
async def sim(action: str):
    if action == "start":
        engine.running = True; engine._log("operator", "SIM", "Simulation started.", "info")
    elif action == "pause":
        engine.running = False; engine._log("operator", "SIM", "Simulation paused.", "info")
    elif action == "reset":
        engine.reset()
    else:
        return {"ok": False, "error": "unknown action"}
    await _bcast()
    return {"ok": True, "running": engine.running}


@app.post("/api/event")
async def event(payload: dict):
    res = engine.apply_event(payload.get("event"), payload.get("target"))
    await _bcast()
    return res


@app.post("/api/safeguard")
async def safeguard(payload: dict):
    res = engine.deploy_safeguard(payload.get("id"), bool(payload.get("deployed")))
    await _bcast()
    return res


@app.post("/api/cyber")
async def cyber(payload: dict):
    res = engine.apply_cyber(payload.get("technique"), payload.get("facility"))
    await _bcast()
    return res


@app.post("/api/cyber_defense")
async def cyber_defense(payload: dict):
    res = engine.deploy_cyber_defense(payload.get("id"), bool(payload.get("deployed")))
    await _bcast()
    return res


@app.post("/api/restore")
async def restore():
    res = engine.restore_all()
    await _bcast()
    return res


@app.get("/api/scenario/presets")
def presets():
    return json.loads((DATA / "scenarios.json").read_text())


@app.post("/api/scenario/nl")
async def scenario_nl_run(payload: dict):
    text = (payload.get("text") or "").strip()
    if not text:
        return {"ok": False, "error": "describe a scenario first"}
    use_ai = NL_AI and payload.get("use_ai", True)
    scn = scenario_nl.compile(text, use_ai=use_ai)
    res = engine.load_scenario(scn)
    await _bcast()
    return {"ok": True, **res, "safeguards": scn.get("safeguards", []), "steps_detail": scn.get("steps", [])}


@app.post("/api/scenario/compare")
def scenario_compare(payload: dict):
    text = (payload.get("text") or "").strip()
    if not text:
        return {"ok": False, "error": "describe a scenario first"}
    use_ai = NL_AI and payload.get("use_ai", True)
    scn = scenario_nl.compile(text, use_ai=use_ai)
    return {"ok": True, **engine.compare_scenario(scn)}


@app.get("/api/report/meta")
def report_meta_get():
    return engine.report_meta


@app.post("/api/report/meta")
def report_meta_set(payload: dict):
    return engine.set_report_meta(payload)


@app.get("/api/report")
def report_json():
    return engine.build_report()


@app.get("/api/report.html", response_class=HTMLResponse)
def report_html():
    return render_html(engine.build_report())


# --- builder (town editing) -------------------------------------------------
@app.get("/api/catalog")
def catalog():
    return {"facility_kinds": world.FACILITY_KINDS}


@app.get("/api/site")
def site():
    return engine.town


@app.post("/api/build")
async def build(payload: dict):
    town = {"name": payload.get("name", "Custom"),
            "facilities": payload.get("facilities") or {},
            "links": payload.get("links") or []}
    if not town["facilities"]:
        return {"ok": False, "error": "no facilities"}
    for f in town["facilities"].values():
        f.setdefault("condition", 1.0); f.setdefault("repair_min", 0.0)
        f.setdefault("params", {}); f.setdefault("flags", {})
    engine.load_town(town, msg=f"Town '{town['name']}' built and loaded.")
    await _bcast()
    return {"ok": True, "facilities": list(town["facilities"])}


# --- WebSocket --------------------------------------------------------------
@app.websocket("/ws")
async def ws(ws: WebSocket):
    await hub.join(ws)
    try:
        await ws.send_json(engine.snapshot())
        while True:
            await ws.receive_text()
    except (WebSocketDisconnect, Exception):
        hub.leave(ws)


# --- static -----------------------------------------------------------------
@app.get("/")
def index():
    return FileResponse(WEB / "index.html")


@app.get("/builder.html")
def builder():
    return FileResponse(WEB / "builder.html")


app.mount("/static", StaticFiles(directory=WEB), name="static")
