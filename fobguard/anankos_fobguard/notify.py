"""SMS and phone-call escalation using the dealership's own Twilio account.

Escalation chain (times are configurable; defaults agreed with Anankos):

    0 min   SMS to the primary contact (security office / after-hours person)
    3 min   no acknowledgement -> automated phone call to the primary contact
    6 min   still nothing      -> SMS and phone call to the backup contact (GM)

The chain stops as soon as anyone acknowledges: "I'm on it" on the board or
dashboard, or replying OK / YES / 1 to the text. Replies are picked up by
polling Twilio, so the dealership doesn't have to expose anything to the
internet. Every text, call and reply is written to the evidence timeline.

Credentials are entered by the dealership after installation (dashboard >
Alerts & Reports) and stored in `notifications.json` next to the evidence
database, readable only by administrators / the service account.
"""

from __future__ import annotations

import base64
import email.utils
import json
import logging
import os
import re
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

from .models import Incident, Severity

log = logging.getLogger("fobguard.notify")

E164 = re.compile(r"^\+[1-9]\d{7,14}$")
ACK_WORDS = re.compile(r"^\s*(ok|okay|yes|y|1|ack|got it|on it|handling|i'?m on it)\b", re.I)

DEFAULTS = {
    "enabled": False,
    "provider": "twilio",
    "twilio": {"account_sid": "", "auth_token": "", "from_number": ""},
    "contacts": {"primary": {"name": "Security office", "phone": ""},
                 "backup": {"name": "General manager", "phone": ""}},
    "when": "after_hours",          # after_hours | always
    "min_severity": "high",
    "call_after_min": 3,
    "backup_after_min": 3,
}


class NotifyError(ValueError):
    pass


def normalize_phone(raw: str) -> str:
    s = re.sub(r"[\s().-]", "", str(raw or ""))
    if s and not s.startswith("+") and len(s) == 10 and s.isdigit():
        s = "+1" + s                      # US/Canada 10-digit convenience
    elif s.startswith("00"):
        s = "+" + s[2:]
    return s


# ---------------------------------------------------------------------------
# Twilio REST client (stdlib only)
# ---------------------------------------------------------------------------

class TwilioClient:
    BASE = "https://api.twilio.com/2010-04-01"

    def __init__(self, sid: str, token: str, from_number: str, base: str | None = None, timeout: float = 15):
        self.sid, self.token, self.from_number = sid, token, from_number
        self.base = (base or os.environ.get("FOBGUARD_TWILIO_BASE") or self.BASE).rstrip("/")
        self.timeout = timeout

    def _req(self, method: str, path: str, data: dict | None = None, query: dict | None = None) -> dict:
        url = f"{self.base}/Accounts/{urllib.parse.quote(self.sid)}/{path}"
        if query:
            url += "?" + urllib.parse.urlencode(query)
        body = urllib.parse.urlencode(data).encode() if data is not None else None
        req = urllib.request.Request(url, data=body, method=method)
        auth = base64.b64encode(f"{self.sid}:{self.token}".encode()).decode()
        req.add_header("Authorization", f"Basic {auth}")
        if body is not None:
            req.add_header("Content-Type", "application/x-www-form-urlencoded")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                return json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            try:
                msg = json.loads(e.read()).get("message", "")
            except Exception:
                msg = ""
            raise NotifyError(f"Twilio error {e.code}: {msg or e.reason}") from e
        except (urllib.error.URLError, OSError) as e:
            raise NotifyError(f"can't reach Twilio: {getattr(e, 'reason', e)}") from e

    def sms(self, to: str, body: str) -> str:
        return self._req("POST", "Messages.json", {"To": to, "From": self.from_number, "Body": body[:1500]}).get("sid", "")

    def call(self, to: str, say: str) -> str:
        twiml = ("<Response>" + "".join(f'<Say voice="alice">{xml_escape(say)}</Say><Pause length="2"/>'
                                        for _ in range(2)) + "</Response>")
        return self._req("POST", "Calls.json", {"To": to, "From": self.from_number, "Twiml": twiml}).get("sid", "")

    def replies(self, since: float) -> list[dict]:
        """Inbound texts to our number since `since` (unix time)."""
        day = time.strftime("%Y-%m-%d", time.gmtime(since - 86400))
        data = self._req("GET", "Messages.json", query={"To": self.from_number, "DateSent>": day, "PageSize": 50})
        out = []
        for m in data.get("messages", []):
            if m.get("direction") not in (None, "inbound"):
                continue
            try:
                ts = email.utils.parsedate_to_datetime(m.get("date_sent") or m.get("date_created")).timestamp()
            except Exception:
                continue
            if ts >= since - 5:
                out.append({"from": m.get("from", ""), "body": m.get("body", ""), "t": ts, "sid": m.get("sid", "")})
        return out


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------

def _restrict(path: Path) -> None:
    """Secrets file: owner/administrators only."""
    try:
        if os.name == "nt":
            subprocess.run(["icacls", str(path), "/inheritance:r", "/grant:r", "*S-1-5-18:F", "*S-1-5-32-544:F"],
                           capture_output=True, timeout=10)
        else:
            os.chmod(path, 0o600)
    except (OSError, subprocess.SubprocessError):
        log.warning("could not restrict permissions on %s", path)


def _merge(base: dict, new: dict) -> dict:
    out = json.loads(json.dumps(base))
    for k, v in (new or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


@dataclass
class Escalation:
    incident: Incident
    start: float
    done: set = field(default_factory=set)
    acked: bool = False
    headline: str = ""
    finished: bool = False


class Notifier:
    def __init__(self, engine, path: str | None = None, clock=time.time, client_factory=None):
        self.engine = engine
        self.path = Path(path) if path else None
        self.clock = clock
        self.client_factory = client_factory or (lambda tw: TwilioClient(tw["account_sid"], tw["auth_token"],
                                                                         tw["from_number"]))
        self.settings = _merge(DEFAULTS, {})
        self.active: dict[int, Escalation] = {}
        self.last_error = ""
        self._lock = threading.RLock()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._seen_replies: set[str] = set()
        self._load()

    # -- settings ------------------------------------------------------------
    def _load(self) -> None:
        if self.path and self.path.exists():
            try:
                self.settings = _merge(DEFAULTS, json.loads(self.path.read_text(encoding="utf-8")))
            except Exception as e:
                log.error("could not read %s: %s", self.path, e)

    def _save(self) -> None:
        if not self.path:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.settings, indent=2), encoding="utf-8")
        _restrict(tmp)
        tmp.replace(self.path)

    def public_settings(self) -> dict:
        """Settings for the dashboard: the auth token is never sent back."""
        s = json.loads(json.dumps(self.settings))
        tok = s["twilio"].pop("auth_token", "")
        s["twilio"]["auth_token_set"] = bool(tok)
        s["configured"] = self.configured()
        s["steps"] = self.describe_steps()
        return s

    def configured(self) -> bool:
        tw, c = self.settings["twilio"], self.settings["contacts"]
        return bool(tw["account_sid"] and tw["auth_token"] and tw["from_number"] and c["primary"]["phone"])

    def update(self, new: dict, who: str) -> dict:
        new = json.loads(json.dumps(new or {}))
        tw = new.get("twilio", {})
        if "auth_token" in tw and not tw["auth_token"]:
            tw.pop("auth_token")                       # blank = keep the saved token
        merged = _merge(self.settings, new)
        # validate
        t = merged["twilio"]
        t["account_sid"] = str(t["account_sid"]).strip()
        if t["account_sid"] and not re.fullmatch(r"AC[0-9a-fA-F]{32}", t["account_sid"]):
            raise NotifyError("Twilio Account SID should look like AC followed by 32 letters/numbers")
        t["from_number"] = normalize_phone(t["from_number"])
        for role in ("primary", "backup"):
            c = merged["contacts"][role]
            c["name"] = re.sub(r"[\x00-\x1f<>]", "", str(c.get("name", "")))[:40] or role.title()
            c["phone"] = normalize_phone(c.get("phone", ""))
        for num, label in ((t["from_number"], "Twilio number"), (merged["contacts"]["primary"]["phone"], "Primary phone"),
                           (merged["contacts"]["backup"]["phone"], "Backup phone")):
            if num and not E164.match(num):
                raise NotifyError(f"{label} must be a full phone number, e.g. +15551234567")
        if merged["when"] not in ("after_hours", "always"):
            raise NotifyError("'when' must be after_hours or always")
        Severity.parse(merged["min_severity"])
        for k in ("call_after_min", "backup_after_min"):
            merged[k] = max(1, min(30, int(merged[k])))
        merged["enabled"] = bool(merged["enabled"])
        if merged["enabled"] and not (t["account_sid"] and t["from_number"] and merged["twilio"]["auth_token"]
                                      and merged["contacts"]["primary"]["phone"]):
            raise NotifyError("To turn text alerts on, fill in the Twilio account, number and the primary phone")
        with self._lock:
            self.settings = merged
            self._save()
        self.engine._audit("notification_settings", f"Text/call alert settings changed by {who[:60] or 'staff'} "
                           f"({'on' if merged['enabled'] else 'off'}, {merged['when'].replace('_', ' ')}).",
                           {"by": who[:60], "enabled": merged["enabled"]})
        return self.public_settings()

    def describe_steps(self) -> list[str]:
        s = self.settings
        p, b = s["contacts"]["primary"], s["contacts"]["backup"]
        a, c = s["call_after_min"], s["call_after_min"] + s["backup_after_min"]
        steps = [f"Right away: text {p['name']}",
                 f"After {a} min without a reply: phone call to {p['name']}"]
        if b.get("phone"):
            steps.append(f"After {c} min: text and call {b['name']}")
        steps.append("Stops as soon as someone replies OK or taps \"I'm on it\"")
        return steps

    def summary(self) -> dict:
        return {"enabled": self.settings["enabled"], "configured": self.configured(),
                "active": len([e for e in self.active.values() if not e.finished]), "last_error": self.last_error}

    # -- messages ------------------------------------------------------------
    def _texts(self, inc: Incident) -> tuple[str, str, str]:
        from .plain import describe
        d = describe(inc, self.engine.names.mapping())
        site = self.engine.cfg.site.name
        case = f" Case {inc.case_number}." if inc.case_number else ""
        sms = (f"FOBGUARD ALERT - {site}: {d['headline']}. Where: {d['where']}.{case} "
               "Do not approach anyone. Reply OK if you are handling it.")
        say = (f"This is FobGuard at {site}. Security alert. {d['headline']}. Location: {d['where']}. "
               "Do not approach anyone alone. Send security to check, and call 9 1 1 if you see someone at a car. "
               "To confirm you are handling this, reply OK to the text message.")
        if inc.drill:
            sms = "DRILL - NOT A REAL INCIDENT. " + sms.replace("Do not approach anyone. ", "") \
                .replace("FOBGUARD ALERT", "FOBGUARD TRAINING DRILL")
            say = ("This is a drill. This is a drill. FobGuard training exercise at " + site + ". "
                   f"{d['headline']}. Location: {d['where']}. Reply OK to the text message to practise "
                   "acknowledging. This is a drill.")
        return sms, say, d["headline"]

    def _record(self, inc: Incident, message: str, details: dict) -> None:
        # attached to this specific incident, so it appears in its police report timeline
        self.engine.incident_note(inc, "notification", message, details)

    # -- escalation ------------------------------------------------------------
    def on_alert(self, inc: Incident) -> None:
        s = self.settings
        if not s["enabled"] or not self.configured():
            return
        if inc.drill:
            if not inc.drill.get("notify"):
                return                                   # drill without texts/calls
        else:
            if inc.severity < Severity.parse(s["min_severity"]):
                return
            if s["when"] == "after_hours" and self.engine.cfg.site.is_open(inc.opened):
                return
        with self._lock:
            esc = self.active.get(inc.id)
            if esc is None:
                self.active[inc.id] = Escalation(inc, self.clock())
            else:
                esc.incident = inc                     # severity/title may have escalated
        self._wake.set()

    def on_ack(self, inc: Incident) -> None:
        with self._lock:
            esc = self.active.get(inc.id)
            if esc is not None and not esc.acked:
                esc.acked = True
        self._wake.set()

    def tick(self, now: float | None = None) -> None:
        """Advance every active escalation. Called by the background thread
        (and directly by tests)."""
        now = self.clock() if now is None else now
        with self._lock:
            items = list(self.active.items())
        if not items:
            return
        try:
            client = self.client_factory(self.settings["twilio"])
        except Exception as e:  # pragma: no cover
            self.last_error = str(e)
            return
        self._poll_replies(client, items)
        s = self.settings
        p, b = s["contacts"]["primary"], s["contacts"]["backup"]
        for inc_id, esc in items:
            if esc.finished:
                continue
            inc = esc.incident
            if inc.drill and inc.drill.get("fast"):
                t_call, t_backup = 30, 60                # tabletop: compressed timing
            else:
                t_call = s["call_after_min"] * 60
                t_backup = (s["call_after_min"] + s["backup_after_min"]) * 60
            if inc.acknowledged_by:
                esc.acked = True
            sms, say, headline = self._texts(inc)
            age = now - esc.start
            if esc.acked:
                if "ack_notice" not in esc.done and esc.done:
                    esc.done.add("ack_notice")
                    contacted = [c for key, c in (("sms_primary", p), ("sms_backup", b)) if key in esc.done]
                    for c in contacted:
                        self._send(client, inc, "sms", c, ("DRILL - " if inc.drill else "") +
                                   f"FobGuard {self.engine.cfg.site.name}: "
                                   f"{inc.acknowledged_by} is handling case {inc.case_number or inc.id}. "
                                   "No further action needed from you.", "acknowledged notice")
                esc.finished = True
                continue
            if "sms_primary" not in esc.done:
                esc.done.add("sms_primary")
                esc.headline = headline
                self._send(client, inc, "sms", p, sms, "step 1: text")
            elif esc.headline and headline != esc.headline:
                esc.headline = headline
                self._send(client, inc, "sms", p, "UPDATE: " + sms, "update: situation changed")
            if age >= t_call and "call_primary" not in esc.done:
                esc.done.add("call_primary")
                self._send(client, inc, "call", p, say, f"step 2: call after {t_call // 60 or t_call}"
                           f"{' min' if t_call >= 60 else ' s'}")
            if age >= t_backup and b.get("phone") and "sms_backup" not in esc.done:
                esc.done.add("sms_backup")
                esc.done.add("call_backup")
                self._send(client, inc, "sms", b, sms, f"step 3: text backup after {t_backup // 60} min")
                self._send(client, inc, "call", b, say, "step 3: call backup")
            if age >= t_backup + 30 * 60:              # keep listening for replies for 30 min, then stop
                esc.finished = True
        with self._lock:
            for k in [k for k, e in self.active.items() if e.finished]:
                del self.active[k]

    def _send(self, client, inc: Incident, kind: str, contact: dict, text: str, step: str) -> None:
        to = contact.get("phone", "")
        if not to:
            return
        try:
            sid = client.sms(to, text) if kind == "sms" else client.call(to, text)
            self.last_error = ""
            self._record(inc, f"{'Text sent to' if kind == 'sms' else 'Phone call placed to'} "
                         f"{contact['name']} ({to[:-4] + '****' if len(to) > 6 else to}) - {step}.",
                         {"channel": kind, "to_name": contact["name"], "step": step, "provider_id": sid, "ok": True})
        except NotifyError as e:
            self.last_error = str(e)
            log.error("%s to %s failed: %s", kind, contact.get("name"), e)
            self._record(inc, f"FAILED to {'text' if kind == 'sms' else 'call'} {contact['name']}: {e}",
                         {"channel": kind, "to_name": contact["name"], "step": step, "ok": False, "error": str(e)})

    def _poll_replies(self, client, items) -> None:
        waiting = [(i, e) for i, e in items if not e.acked and not e.finished and e.done]
        if not waiting:
            return
        since = min(e.start for _, e in waiting)
        try:
            replies = client.replies(since)
        except NotifyError as e:
            self.last_error = str(e)
            return
        phones = {c["phone"]: c["name"] for c in self.settings["contacts"].values() if c.get("phone")}
        for r in sorted(replies, key=lambda r: r["t"]):
            key = r.get("sid") or f"{r['from']}{r['t']}"
            if key in self._seen_replies or r["from"] not in phones:
                continue
            self._seen_replies.add(key)
            if not ACK_WORDS.match(r["body"] or ""):
                continue
            # newest waiting incident the person was texted about
            inc_id, esc = max(waiting, key=lambda x: x[1].start)
            if r["t"] < esc.start - 5:
                continue
            self.engine.acknowledge(inc_id, phones[r["from"]], via=f"text reply \"{r['body'][:20]}\"")
            esc.acked = True

    def send_test(self, kind: str, who: str) -> str:
        if not self.configured():
            raise NotifyError("Fill in the Twilio account, number and primary phone first")
        client = self.client_factory(self.settings["twilio"])
        p = self.settings["contacts"]["primary"]
        site = self.engine.cfg.site.name
        if kind == "call":
            client.call(p["phone"], f"This is a test call from FobGuard at {site}. No action is needed.")
        else:
            client.sms(p["phone"], f"TEST from FobGuard at {site}: text alerts are working. No action needed.")
        self.engine._audit("notification", f"Test {'call' if kind == 'call' else 'text'} sent to {p['name']} "
                           f"(requested by {who[:60] or 'staff'}).", {"test": True, "channel": kind})
        return f"Test {'call placed' if kind == 'call' else 'text sent'} to {p['name']}."

    # -- thread ----------------------------------------------------------------
    def start(self) -> threading.Thread:
        def run():
            while not self._stop.is_set():
                try:
                    self.tick()
                except Exception:  # never let alerting die
                    log.exception("notification tick failed")
                self._wake.wait(10)
                self._wake.clear()
        t = threading.Thread(target=run, daemon=True, name="notifier")
        t.start()
        return t

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
