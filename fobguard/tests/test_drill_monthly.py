"""Training drills and the monthly security report."""
import datetime as dt
import json
import re
import time
import urllib.request
import zlib

import pytest

from anankos_fobguard.config import AlertConfig, Config, MonitorConfig
from anankos_fobguard.drill import DrillError
from anankos_fobguard.engine import Engine, make_monitor
from anankos_fobguard.models import Severity
from anankos_fobguard.monthly import build_monthly_report, coverage
from anankos_fobguard.plain import board
from anankos_fobguard.report import build_case_package
from anankos_fobguard.simulate import SCENARIOS
from anankos_fobguard.store import Store

SID = "AC" + "0" * 32


def make_engine(tmp_path):
    cfg = Config()
    cfg.site.name = "Example Motors"
    cfg.site.timezone = "America/Chicago"
    cfg.alerts = AlertConfig(sinks=[])
    cfg.monitors = [MonitorConfig(name="lot-315", source="sim", zone="lot"),
                    MonitorConfig(name="keyroom-315", source="sim", zone="key_storage")]
    (tmp_path / "data").mkdir(exist_ok=True)
    return Engine(cfg, store=Store(str(tmp_path / "data" / "fobguard.db")))


class FakeTwilio:
    def __init__(self):
        self.sent = []

    def __call__(self, tw):
        return self

    def sms(self, to, body):
        self.sent.append(("sms", to, body))
        return "SM1"

    def call(self, to, say):
        self.sent.append(("call", to, say))
        return "CA1"

    def replies(self, since):
        return []


def run_drill(eng, scenario="rolljam", zone="lot", **kw):
    st = eng.drills.start(scenario, zone, "Jordan (GM)", blocking=True, realtime=False, **kw)
    return st, [eng.correlator.get(i) for i in st["incident_ids"]]


def test_drill_runs_end_to_end_and_is_marked_everywhere(tmp_path):
    eng = make_engine(tmp_path)
    st, incs = run_drill(eng)
    inc = incs[0]
    assert inc.drill and inc.case_number.startswith("DRILL-") and inc.verdict == "drill"
    assert inc.title == "RollJam-style capture and replay" and inc.severity == Severity.CRITICAL
    assert all(d.message.startswith("DRILL:") for d in inc.detections if d.details.get("drill"))
    b = board(eng)
    assert b["current"]["drill"] and b["state"] == "alert"
    # real sensors were untouched: no real incidents, no drill codes in the real detector history
    assert [i for i in eng.correlator.incidents if not i.drill] == []
    assert eng.detectors.codes == [] and eng.detectors.jams == []
    # its own evidence package, labelled as a drill, with only drill radio frames
    pkg = build_case_package(eng, inc.id, "Jordan")
    pdf = pkg["pdf"]
    text = "".join(zlib.decompress(m).decode("latin-1") for m in re.findall(rb"stream\n(.*?)\nendstream", pdf, re.S))
    assert "TRAINING DRILL" in text and "Drill simulator" in text
    assert pkg["case_number"].startswith("DRILL-")
    assert eng.store.verify_ledger()["ok"]


def test_real_alert_outranks_drill_and_never_merges(tmp_path):
    eng = make_engine(tmp_path)
    run_drill(eng)
    # a real replay on the lot right after the drill
    st = eng.monitors["lot-315"]
    st.dsp = make_monitor(eng.cfg, st.cfg)
    for t0, iq in SCENARIOS["replay"](start_time=eng.now + 5, seed=77).blocks(st.cfg.block_size):
        eng.handle_block("lot-315", t0, iq)
    real = [i for i in eng.correlator.incidents if not i.drill]
    assert len(real) == 1 and not any(d.details.get("drill") for d in real[0].detections)
    assert not real[0].case_number.startswith("DRILL")
    assert board(eng)["current"]["drill"] is False            # the real event is on screen


def test_drill_texts_and_calls_are_marked_and_fast(tmp_path):
    eng = make_engine(tmp_path)
    fake, now = FakeTwilio(), [1000.0]
    eng.notifier.client_factory = fake
    eng.notifier.clock = lambda: now[0]
    eng.notifier.update({"enabled": True, "twilio": {"account_sid": SID, "auth_token": "x", "from_number": "+15550000000"},
                         "contacts": {"primary": {"name": "Security", "phone": "+15551112222"},
                                      "backup": {"name": "GM", "phone": "+15553334444"}}}, "x")
    run_drill(eng, notify=True, fast=True, after_hours=False)   # even in business hours, drills can ring phones
    eng.notifier.tick(now[0])
    eng.notifier.tick(now[0] + 31)
    eng.notifier.tick(now[0] + 61)
    kinds = [(k, to) for k, to, _ in fake.sent]
    assert kinds[:4] == [("sms", "+15551112222"), ("call", "+15551112222"), ("sms", "+15553334444"), ("call", "+15553334444")]
    assert all(b.startswith("DRILL - NOT A REAL INCIDENT") for k, _, b in fake.sent if k == "sms")
    assert all(b.startswith("This is a drill") for k, _, b in fake.sent if k == "call")


def test_drill_without_notifications_sends_nothing(tmp_path):
    eng = make_engine(tmp_path)
    fake = FakeTwilio()
    eng.notifier.client_factory = fake
    eng.notifier.update({"enabled": True, "twilio": {"account_sid": SID, "auth_token": "x", "from_number": "+15550000000"},
                         "contacts": {"primary": {"name": "Security", "phone": "+15551112222"}}}, "x")
    run_drill(eng, notify=False)
    eng.notifier.tick(time.time())
    assert fake.sent == []


def test_relay_drill_and_validation(tmp_path):
    eng = make_engine(tmp_path)
    with pytest.raises(DrillError):
        eng.drills.start("teleport", "lot", "x")
    with pytest.raises(DrillError):
        eng.drills.start("replay", "nowhere", "x")
    st, incs = run_drill(eng, "relay", "lot")                 # relay drills always run in the key room
    assert st["zone"] == "key_storage" and incs[0].title.startswith("Stored key")


def test_monthly_report(tmp_path):
    eng = make_engine(tmp_path)
    now = time.time()
    for k in range(24):                                       # 2 hours of heartbeats
        t = now - 7200 + k * 300
        eng.store.heartbeat(t, "lot-315", True)
        eng.store.heartbeat(t, "keyroom-315", not (10 <= k < 14))   # 20 min outage
    cov = {c["sensor"]: c for c in coverage(eng.store, eng.cfg.monitors, now - 86400, now + 1, now)}
    assert cov["lot-315"]["coverage"] == pytest.approx(1.0)
    assert cov["keyroom-315"]["coverage"] == pytest.approx(20 / 24)
    assert 15 * 60 <= cov["keyroom-315"]["longest_gap"] <= 25 * 60
    run_drill(eng)
    month = dt.datetime.fromtimestamp(now, eng.cfg.site.tz()).strftime("%Y-%m")
    r = build_monthly_report(eng, month, "Jordan (GM)")
    text = "".join(zlib.decompress(m).decode("latin-1") for m in re.findall(rb"stream\n(.*?)\nendstream", r["pdf"], re.S))
    text = text.replace("\\(", "(").replace("\\)", ")")      # PDF string escapes
    for needle in ("Monthly Security Report", "1 held", "DRILL-", "Reviewed by (General Manager)", "PASSED",
                   "0 event(s)"):                             # the drill's after-hours use is not counted as real
        assert needle in text, needle
    assert any(e["kind"] == "monthly_report" for e in eng.store.ledger_window(0, 9e12))
    with pytest.raises(Exception):
        build_monthly_report(eng, "2099-01", "x")


def test_drill_and_monthly_api(tmp_path):
    from anankos_fobguard.dashboard import Dashboard
    eng = make_engine(tmp_path)
    dash = Dashboard(eng, "127.0.0.1", 0, token="t")
    dash.start()
    base = f"http://127.0.0.1:{dash.httpd.server_address[1]}"
    try:
        d = json.load(urllib.request.urlopen(base + "/api/drill?token=t"))
        assert {s["id"] for s in d["scenarios"]} >= {"rolljam", "relay"} and d["status"] is None
        bad = urllib.request.Request(base + "/api/drill/start?token=t", method="POST",
                                     data=json.dumps({"scenario": "x", "zone": "lot"}).encode())
        with pytest.raises(urllib.error.HTTPError):
            urllib.request.urlopen(bad)
        m = json.load(urllib.request.urlopen(base + "/api/reports/months?token=t"))
        resp = urllib.request.urlopen(f"{base}/api/reports/monthly?token=t&month={m['months'][0]['id']}&by=Jordan")
        assert resp.headers["Content-Type"] == "application/pdf" and resp.read().startswith(b"%PDF")
    finally:
        dash.stop()
