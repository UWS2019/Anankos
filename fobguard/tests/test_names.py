import datetime as dt
import json
import urllib.request

import pytest

from anankos_fobguard.alerts import render_text
from anankos_fobguard.config import AlertConfig, Config, MonitorConfig
from anankos_fobguard.detectors import Baseline
from anankos_fobguard.engine import Engine
from anankos_fobguard.names import NameError_
from anankos_fobguard.plain import board
from anankos_fobguard.store import Store

CLOSED = dt.datetime(2026, 11, 25, 3, 0, tzinfo=dt.timezone.utc).timestamp()


def site(tmp_path=None, scenario="rolljam"):
    cfg = Config()
    cfg.site.timezone = "UTC"
    cfg.alerts = AlertConfig(sinks=[])
    cfg.monitors = [MonitorConfig(name="lot-315", source="sim", scenario=scenario, zone="lot"),
                    MonitorConfig(name="keyroom-315", source="sim", scenario="normal", zone="key_storage")]
    store = None
    if tmp_path is not None:
        cfg.storage_path = str(tmp_path / "fobguard.db")
        store = Store(cfg.storage_path)
    return Engine(cfg, store=store, baseline=Baseline())


def test_rename_areas_and_sensors_everywhere(tmp_path):
    eng = site(tmp_path)
    changes = eng.rename({"lot": "Lot 3 – Used Cars", "key_storage": "Key cabinet, sales office"},
                         {"lot-315": "Pole by the service exit"}, "Jordan")
    assert len(changes) == 3
    eng.run_offline(start_time=CLOSED)
    # status board speaks the dealership's language
    b = board(eng)
    assert b["current"]["where"].startswith("Lot 3 – Used Cars")
    assert "Look at the cameras for Lot 3 – Used Cars" in " ".join(b["current"]["steps"])
    # dashboard
    st = eng.status()
    lot = next(m for m in st["monitors"] if m["name"] == "lot-315")
    assert lot["label"] == "Pole by the service exit" and lot["zone_label"] == "Lot 3 – Used Cars"
    assert "Lot 3 – Used Cars" in st["incidents"][0]["zone_label"]
    # alerts sent to phones / email
    subject, body = render_text(eng.cfg, eng.correlator.incidents[0], "", eng.names)
    assert "Lot 3 – Used Cars" in body and "Pole by the service exit" in body
    # audit trail
    audit = [d for d in eng.detections if d.kind == "names_changed"]
    assert audit and audit[0].details["by"] == "Jordan" and "Lot 3" in audit[0].message


def test_names_persist_and_reset(tmp_path):
    eng = site(tmp_path)
    eng.rename({"lot": "North Lot"}, {}, "Sam")
    eng2 = site(tmp_path)                             # simulated restart
    assert eng2.names.zone("lot") == "North Lot"
    assert eng2.rename({"lot": ""}, {}, "Sam") == ['Area "North Lot" renamed to "the lot"']
    assert site(tmp_path).names.zone("lot") == "the lot"


def test_name_validation():
    eng = site()
    with pytest.raises(NameError_):
        eng.rename({"lot-9": "Nope"}, {}, "x")          # areas come from the configured sensors
    eng.rename({"lot": "  <b>Back\tlot</b>   " + "x" * 100}, {}, "x")
    name = eng.names.zone("lot")
    assert "<" not in name and "\t" not in name and len(name) <= 48 and name.startswith("bBack lot/b")


def test_names_api():
    from anankos_fobguard.dashboard import Dashboard
    eng = site()
    dash = Dashboard(eng, "127.0.0.1", 0, token="t")
    dash.start()
    base = f"http://127.0.0.1:{dash.httpd.server_address[1]}"
    try:
        d = json.load(urllib.request.urlopen(base + "/api/names?token=t"))
        assert [z["key"] for z in d["zones"]] == ["lot", "key_storage"]
        req = urllib.request.Request(base + "/api/names?token=t", method="POST",
                                     data=json.dumps({"zones": {"lot": "Lot A"}, "by": "Jordan"}).encode())
        r = json.load(urllib.request.urlopen(req))
        assert r["changes"] == ['Area "the lot" renamed to "Lot A"'] and r["zones"][0]["name"] == "Lot A"
        bad = urllib.request.Request(base + "/api/names?token=t", method="POST",
                                     data=json.dumps({"sensors": {"ghost": "x"}}).encode())
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(bad)
        assert e.value.code == 400
        with pytest.raises(urllib.error.HTTPError) as e:              # token required to rename
            urllib.request.urlopen(urllib.request.Request(base + "/api/names", method="POST", data=b"{}"))
        assert e.value.code == 401
    finally:
        dash.stop()


def test_where_names_the_serious_place_first():
    eng = site()
    eng.rename({"lot": "Lot 1", "key_storage": "the key cabinet"}, {}, "x")
    eng.run_offline(start_time=CLOSED)
    cur = board(eng)["current"]
    assert cur["where"] == "Lot 1"                   # the RollJam happened here
    assert cur["also"] == "the key cabinet"          # lesser after-hours activity
    assert "Lot 1" in cur["steps"][1] and "key cabinet" not in cur["steps"][1]
