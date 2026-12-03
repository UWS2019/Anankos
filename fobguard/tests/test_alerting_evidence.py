"""SMS/call escalation, crew mode, case numbers, tamper-evident log, police report."""
import datetime as dt
import hashlib
import json
import re
import threading
import urllib.parse
import urllib.request
import zipfile
import zlib
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from anankos_fobguard.config import AlertConfig, Config, MonitorConfig
from anankos_fobguard.detectors import Baseline
from anankos_fobguard.engine import Engine
from anankos_fobguard.models import Severity
from anankos_fobguard.notify import NotifyError, TwilioClient
from anankos_fobguard.report import build_case_package
from anankos_fobguard.simulate import SCENARIOS
from anankos_fobguard.store import Store

# Wednesday 2026-12-02 02:13 in Chicago = closed
CLOSED = dt.datetime(2026, 12, 2, 8, 13, tzinfo=dt.timezone.utc).timestamp()
OPEN = dt.datetime(2026, 12, 2, 20, 0, tzinfo=dt.timezone.utc).timestamp()
SID = "AC" + "0" * 32


def make_engine(tmp_path, monitors=None):
    cfg = Config()
    cfg.site.name = "Example Motors"
    cfg.site.timezone = "America/Chicago"
    cfg.alerts = AlertConfig(sinks=[])
    cfg.storage_path = str(tmp_path / "data" / "fobguard.db")
    (tmp_path / "data").mkdir(exist_ok=True)
    cfg.monitors = monitors or [MonitorConfig(name="lot-315", source="sim", zone="lot")]
    return Engine(cfg, store=Store(cfg.storage_path), baseline=Baseline())


_seeds = iter(range(100, 10_000))


def feed(eng, scenario, start, monitor="lot-315"):
    """Play a simulated scenario into one sensor. Each feed gets its own random
    codes (a new seed) and a fresh radio front-end, whose clock starts at `start`
    (a real sensor's clock is continuous, so back-to-back feeds would otherwise
    land seconds apart instead of at the requested time)."""
    from anankos_fobguard.engine import make_monitor
    st = eng.monitors[monitor]
    st.dsp = make_monitor(eng.cfg, st.cfg)
    for t0, iq in SCENARIOS[scenario](start_time=start, seed=next(_seeds)).blocks(st.cfg.block_size):
        eng.handle_block(monitor, t0, iq)


class FakeTwilio:
    def __init__(self):
        self.sent, self.inbound = [], []

    def __call__(self, tw):
        return self

    def sms(self, to, body):
        self.sent.append(("sms", to, body))
        return f"SM{len(self.sent)}"

    def call(self, to, say):
        self.sent.append(("call", to, say))
        return f"CA{len(self.sent)}"

    def replies(self, since):
        return [r for r in self.inbound if r["t"] >= since - 5]


def configure(eng, fake, clock):
    eng.notifier.client_factory = fake
    eng.notifier.clock = clock
    eng.notifier.update({"enabled": True, "twilio": {"account_sid": SID, "auth_token": "secret", "from_number": "+15550000000"},
                         "contacts": {"primary": {"name": "Security office", "phone": "(555) 111-2222"},
                                      "backup": {"name": "GM", "phone": "+15553334444"}}}, "Jordan")


# ------------------------------------------------------------------ escalation

def test_escalation_text_then_call_then_gm_and_reply_ok_acks(tmp_path):
    eng = make_engine(tmp_path)
    fake, now = FakeTwilio(), [1000.0]
    configure(eng, fake, lambda: now[0])
    assert eng.notifier.settings["contacts"]["primary"]["phone"] == "+15551112222"     # normalised
    feed(eng, "rolljam", CLOSED)
    inc = eng.correlator.incidents[0]
    n = eng.notifier
    n.tick(now[0])
    assert [s[:2] for s in fake.sent] == [("sms", "+15551112222")]
    assert "steal a car" in fake.sent[0][2] and "Reply OK" in fake.sent[0][2] and inc.case_number in fake.sent[0][2]
    n.tick(now[0] + 179)
    assert len(fake.sent) == 1                                     # nothing before 3 min
    n.tick(now[0] + 181)
    assert fake.sent[-1][:2] == ("call", "+15551112222")           # automated call after 3 min
    assert "Do not approach anyone" in fake.sent[-1][2]
    n.tick(now[0] + 361)
    assert [s[:2] for s in fake.sent[-2:]] == [("sms", "+15553334444"), ("call", "+15553334444")]   # GM
    # security replies OK -> acknowledged, everyone told, chain stops
    fake.inbound.append({"from": "+15551112222", "body": "ok on my way", "t": now[0] + 400, "sid": "SMr1"})
    n.tick(now[0] + 405)
    assert inc.acknowledged_by == "Security office"
    n.tick(now[0] + 410)
    tail = [s for s in fake.sent[5:]]
    assert tail and all(s[0] == "sms" and "is handling case" in s[2] for s in tail)
    count = len(fake.sent)
    n.tick(now[0] + 2000)
    assert len(fake.sent) == count and not n.active
    # every step is on the incident's timeline (evidence)
    notes = [d for d in inc.detections if d.kind == "notification"]
    assert len(notes) >= 5 and any("Phone call placed to GM" in d.message for d in notes)
    assert any(d.kind == "acknowledged" and "text reply" in d.details["via"] for d in inc.detections)


def test_ack_on_board_stops_escalation(tmp_path):
    eng = make_engine(tmp_path)
    fake, now = FakeTwilio(), [1000.0]
    configure(eng, fake, lambda: now[0])
    feed(eng, "replay", CLOSED)
    eng.notifier.tick(now[0])
    eng.acknowledge(eng.correlator.incidents[0].id, "Ray", via="status board")
    eng.notifier.tick(now[0] + 200)
    assert [s[0] for s in fake.sent] == ["sms", "sms"]           # alert + "Ray is handling", no call


def test_no_texts_during_business_hours_or_when_off(tmp_path):
    eng = make_engine(tmp_path)
    fake = FakeTwilio()
    configure(eng, fake, lambda: 1000.0)
    feed(eng, "replay", OPEN)
    eng.notifier.tick(1000.0)
    assert fake.sent == []                                         # after-hours only (default)
    eng.notifier.update({"enabled": False}, "x")
    feed(eng, "rolljam", CLOSED + 3600)
    eng.notifier.tick(1000.0)
    assert fake.sent == []


def test_notification_settings_validation_and_secret_handling(tmp_path):
    eng = make_engine(tmp_path)
    n = eng.notifier
    with pytest.raises(NotifyError):
        n.update({"twilio": {"account_sid": "nope"}}, "x")
    with pytest.raises(NotifyError):
        n.update({"contacts": {"primary": {"phone": "12"}}}, "x")
    with pytest.raises(NotifyError):
        n.update({"enabled": True}, "x")                          # can't enable without credentials
    configure(eng, FakeTwilio(), lambda: 0)
    pub = n.public_settings()
    assert "auth_token" not in pub["twilio"] and pub["twilio"]["auth_token_set"] and pub["configured"]
    n.update({"twilio": {"auth_token": ""}}, "x")                 # blank keeps the saved token
    assert n.settings["twilio"]["auth_token"] == "secret"
    saved = json.loads((tmp_path / "data" / "notifications.json").read_text())
    assert saved["twilio"]["auth_token"] == "secret"
    import os, stat
    if os.name != "nt":
        assert stat.S_IMODE(os.stat(tmp_path / "data" / "notifications.json").st_mode) == 0o600


def test_twilio_client_wire_format():
    got = []

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            n = int(self.headers["Content-Length"])
            got.append((self.path, self.headers["Authorization"], urllib.parse.parse_qs(self.rfile.read(n).decode())))
            self.send_response(201)
            self.end_headers()
            self.wfile.write(b'{"sid": "SM123"}')

        def do_GET(self):
            got.append((self.path, self.headers["Authorization"], None))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps({"messages": [
                {"from": "+15551112222", "body": "OK", "direction": "inbound", "sid": "SMx",
                 "date_sent": "Wed, 02 Dec 2026 08:20:00 +0000"}]}).encode())

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    c = TwilioClient(SID, "tok", "+15550000000", base=f"http://127.0.0.1:{srv.server_port}")
    try:
        assert c.sms("+15551112222", "hello") == "SM123"
        c.call("+15551112222", "Alert & <stuff>")
        replies = c.replies(dt.datetime(2026, 12, 2, 8, 15, tzinfo=dt.timezone.utc).timestamp())
    finally:
        srv.shutdown()
    path, auth, form = got[0]
    assert path == f"/Accounts/{SID}/Messages.json" and auth.startswith("Basic ")
    assert form["To"] == ["+15551112222"] and form["From"] == ["+15550000000"] and form["Body"] == ["hello"]
    assert "<Say" in got[1][2]["Twiml"][0] and "&amp; &lt;stuff&gt;" in got[1][2]["Twiml"][0]
    assert replies and replies[0]["body"] == "OK"


# ------------------------------------------------------------------ crew mode

def test_crew_mode_quiets_normal_use_but_not_attacks(tmp_path):
    eng = make_engine(tmp_path, [MonitorConfig(name="lot-315", source="sim", zone="lot"),
                                 MonitorConfig(name="keyroom-315", source="sim", zone="key_storage")])
    eng.now = CLOSED
    eng.start_crew("Detail crew (Ana)", 4)
    feed(eng, "normal", CLOSED)                          # crew using remotes after hours
    feed(eng, "relay", CLOSED + 60, monitor="keyroom-315")  # crew taking keys from the key room
    assert [i for i in eng.correlator.incidents if i.severity >= Severity.MEDIUM] == []
    quiet = [d for d in eng.detections if d.details.get("crew_on_site")]
    assert quiet and all(d.severity == Severity.INFO for d in quiet)
    feed(eng, "rolljam", CLOSED + 600)                   # a real attack during crew mode
    assert max(i.severity for i in eng.correlator.incidents) == Severity.CRITICAL
    assert eng.crew_status()["by"] == "Detail crew (Ana)"
    eng.end_crew("Ana")
    assert eng.crew_status() is None


# ------------------------------------------------------------- case numbers etc.

def test_case_numbers_are_date_based(tmp_path):
    eng = make_engine(tmp_path)
    feed(eng, "replay", CLOSED)
    feed(eng, "replay", CLOSED + 3600)
    cases = [i.case_number for i in eng.correlator.incidents]
    assert cases == ["20261202", "20261202-2"]                 # local date (Chicago), not UTC
    eng2 = make_engine(tmp_path)                               # restart keeps counting
    feed(eng2, "replay", CLOSED + 7200)
    assert eng2.correlator.incidents[0].case_number == "20261202-3"


def test_ledger_detects_tampering(tmp_path):
    eng = make_engine(tmp_path)
    feed(eng, "replay", CLOSED)
    v = eng.store.verify_ledger()
    assert v["ok"] and v["records"] > 3
    eng.store.db.execute("UPDATE ledger SET data = replace(data, 'replay', 'nothing') WHERE kind = 'detection'")
    eng.store.db.commit()
    bad = eng.store.verify_ledger()
    assert not bad["ok"] and bad["first_bad"] is not None


def test_verdicts_and_false_alarm_count(tmp_path):
    eng = make_engine(tmp_path)
    feed(eng, "replay", CLOSED)
    inc = eng.correlator.incidents[0]
    with pytest.raises(ValueError):
        eng.set_verdict(inc.id, "maybe", "x")
    eng.set_verdict(inc.id, "false_alarm", "Jordan")
    assert eng.store.get_incident(inc.id)["verdict"] == "false_alarm"
    # stats count incidents opened this calendar month (site time); simulated date may differ
    assert eng.false_alarm_stats()["limit"] == 10


# --------------------------------------------------------------------- report

def _pdf_text(pdf: bytes) -> str:
    out = []
    for m in re.finditer(rb"stream\n(.*?)\nendstream", pdf, re.S):
        try:
            out.append(zlib.decompress(m.group(1)).decode("latin-1"))
        except zlib.error:
            pass
    return "".join(out)


def test_police_evidence_package(tmp_path):
    eng = make_engine(tmp_path)
    eng.rename({"lot": "Lot 1 - New Inventory"}, {"lot-315": "Pole by the service exit"}, "Jordan")
    feed(eng, "rolljam", CLOSED)
    inc = eng.correlator.incidents[0]
    eng.acknowledge(inc.id, "Ray", via="text reply")
    r = build_case_package(eng, inc.id, "Jordan (GM)")
    assert r["case_number"] == "20261202"
    z = zipfile.ZipFile(r["zip_path"])
    names = z.namelist()
    root = "Case_20261202/"
    for f in ("Case_20261202_Report.pdf", "timeline.csv", "raw_rf_frames.csv", "ledger.jsonl", "MANIFEST.txt", "README.txt"):
        assert root + f in names
    iq = [n for n in names if n.endswith(".cf32")]
    assert any("replay" in n for n in iq) and any("jamming" in n for n in iq)     # raw RF evidence
    # every file's SHA-256 matches the manifest
    manifest = z.read(root + "MANIFEST.txt").decode()
    for line in manifest.splitlines():
        m = re.match(r"([0-9a-f]{64})  (.+)$", line)
        if m:
            assert hashlib.sha256(z.read(root + m.group(2))).hexdigest() == m.group(1), m.group(2)
    # IQ sidecar is self-describing and its hash matches the samples
    side = json.loads(z.read([n for n in names if n.endswith("replay.json")][0]))
    data = z.read([n for n in iq if "replay" in n][0])
    assert side["sha256"] == hashlib.sha256(data).hexdigest() and side["sample_rate_hz"] == 1.024e6
    # PDF content
    pdf = z.read(root + "Case_20261202_Report.pdf")
    assert pdf.startswith(b"%PDF-1.4") and pdf.rstrip().endswith(b"%%EOF")
    text = _pdf_text(pdf)
    for needle in ("Case number 20261202", "Chain of Custody", "Lot 1 - New Inventory", "Pole by the service exit",
                   "PASSED", "Replayed key code", "Ray at"):
        assert needle in text, needle
    # raw frames CSV has full symbol data, and the replayed fingerprint appears twice
    rows = z.read(root + "raw_rf_frames.csv").decode("utf-8-sig").splitlines()
    fps = [row.split(",")[12] for row in rows[1:]]
    assert any(fps.count(f) >= 2 for f in fps)
    # the release itself is in the tamper-evident log and on the incident
    assert any(e["kind"] == "report_generated" for e in eng.store.ledger_window(0, 9e12))
    assert any(d.kind == "report_generated" for d in inc.detections)
    assert eng.store.verify_ledger()["ok"]


def test_report_and_crew_api(tmp_path):
    from anankos_fobguard.dashboard import Dashboard
    eng = make_engine(tmp_path)
    feed(eng, "replay", CLOSED)
    dash = Dashboard(eng, "127.0.0.1", 0, token="t")
    dash.start()
    base = f"http://127.0.0.1:{dash.httpd.server_address[1]}"

    def post(path, body):
        req = urllib.request.Request(base + path + "?token=t", data=json.dumps(body).encode(), method="POST")
        try:
            return 200, json.load(urllib.request.urlopen(req))
        except urllib.error.HTTPError as e:
            return e.code, json.load(e)
    try:
        inc_id = eng.correlator.incidents[0].id
        resp = urllib.request.urlopen(f"{base}/api/incidents/{inc_id}/report?token=t&by=Jordan")
        assert resp.headers["Content-Type"] == "application/zip"
        assert len(resp.headers["X-Package-SHA256"]) == 64
        assert zipfile.ZipFile(__import__("io").BytesIO(resp.read())).namelist()
        assert post("/api/crew", {"by": "Ana", "hours": 2})[0] == 200
        assert json.load(urllib.request.urlopen(base + "/api/status?token=t"))["crew"]["by"] == "Ana"
        assert post(f"/api/incidents/{inc_id}/verdict", {"verdict": "real", "by": "Jordan"})[0] == 200
        assert post("/api/notifications", {"settings": {"contacts": {"primary": {"phone": "x1"}}}})[0] == 400
        s = json.load(urllib.request.urlopen(base + "/api/notifications?token=t"))
        assert "auth_token" not in s["twilio"] and s["steps"][0].startswith("Right away: text")
        h = json.load(urllib.request.urlopen(base + "/api/history?token=t"))
        assert h["incidents"][0]["case_number"] == "20261202"
    finally:
        dash.stop()


def test_settings_changes_never_land_in_incident_timelines(tmp_path):
    eng = make_engine(tmp_path)
    feed(eng, "replay", CLOSED)
    inc = eng.correlator.incidents[0]
    before = len(inc.detections)
    configure(eng, FakeTwilio(), lambda: 0)
    eng.rename({"lot": "Lot 9"}, {}, "x")
    eng.start_crew("Ana", 1)
    assert len(inc.detections) == before
    assert {"notification_settings", "names_changed", "crew_mode"} <= {d.kind for d in eng.detections}
    rows = eng.store._rows("SELECT kind, incident_id FROM detections WHERE kind IN "
                           "('notification_settings','names_changed','crew_mode')")
    assert rows and all(r["incident_id"] is None for r in rows)
    assert eng.store.verify_ledger()["ok"]



def test_data_files_live_next_to_the_database_in_use(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    cfg = Config()
    cfg.alerts = AlertConfig(sinks=[])
    cfg.monitors = [MonitorConfig(name="lot-315", source="sim", zone="lot")]   # storage_path left default
    (tmp_path / "db").mkdir()
    eng = Engine(cfg, store=Store(str(tmp_path / "db" / "x.db")), baseline=Baseline())
    feed(eng, "replay", CLOSED)
    assert eng.data_dir == (tmp_path / "db").resolve()
    assert list((tmp_path / "db" / "evidence").rglob("*.cf32"))
    assert not (tmp_path / "evidence").exists()
