"""SQLite evidence store.

Besides queryable tables (packets, detections, incidents), every recorded
event is appended to a hash-chained **ledger**: each entry stores the SHA-256
of the previous entry, so deleting, inserting or editing any record breaks the
chain from that point on. `verify_ledger()` recomputes it; police reports
include the result and the chain's head hash.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import time

from .models import Detection, Incident, Packet

SCHEMA = """
CREATE TABLE IF NOT EXISTS packets (
  id INTEGER PRIMARY KEY, t REAL, monitor TEXT, zone TEXT, freq_mhz REAL, rssi_dbfs REAL,
  modulation TEXT, unit_us REAL, length INTEGER, repeats INTEGER, fingerprint TEXT, symbols TEXT);
CREATE INDEX IF NOT EXISTS packets_t ON packets(t);
CREATE TABLE IF NOT EXISTS detections (
  id INTEGER PRIMARY KEY, incident_id INTEGER, t REAL, kind TEXT, severity TEXT,
  monitor TEXT, zone TEXT, message TEXT, details TEXT);
CREATE INDEX IF NOT EXISTS detections_t ON detections(t);
CREATE TABLE IF NOT EXISTS incidents (
  id INTEGER PRIMARY KEY, opened REAL, updated REAL, severity TEXT, title TEXT, zone TEXT,
  kinds TEXT, acknowledged_by TEXT, acknowledged_at REAL);
CREATE TABLE IF NOT EXISTS ledger (
  seq INTEGER PRIMARY KEY, t REAL, recorded REAL, kind TEXT, data TEXT, prev TEXT, hash TEXT);
CREATE INDEX IF NOT EXISTS ledger_t ON ledger(t);
CREATE TABLE IF NOT EXISTS heartbeats (t REAL, monitor TEXT, online INTEGER);
CREATE INDEX IF NOT EXISTS heartbeats_t ON heartbeats(t);
"""

# columns added after the first release (migrated in place)
MIGRATIONS = [
    ("incidents", "case_number", "TEXT"),
    ("incidents", "verdict", "TEXT"),
    ("incidents", "verdict_by", "TEXT"),
    ("incidents", "verdict_at", "REAL"),
    ("incidents", "drill", "TEXT"),
]

GENESIS = "0" * 64


def _canon(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str, ensure_ascii=False)


def entry_hash(prev: str, seq: int, t: float, kind: str, data: str) -> str:
    return hashlib.sha256(f"{prev}|{seq}|{t!r}|{kind}|{data}".encode("utf-8")).hexdigest()


class Store:
    def __init__(self, path: str):
        self.path = path
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.executescript(SCHEMA)
        for table, col, typ in MIGRATIONS:
            cols = {r[1] for r in self.db.execute(f"PRAGMA table_info({table})")}
            if col not in cols:
                self.db.execute(f"ALTER TABLE {table} ADD COLUMN {col} {typ}")
        self.db.commit()
        self.lock = threading.Lock()
        row = self.db.execute("SELECT seq, hash FROM ledger ORDER BY seq DESC LIMIT 1").fetchone()
        self._seq, self._head = (row[0], row[1]) if row else (0, GENESIS)

    # -- ledger --------------------------------------------------------------
    def _append(self, kind: str, t: float, data: dict) -> None:
        """Caller holds self.lock."""
        payload = _canon(data)
        seq = self._seq + 1
        h = entry_hash(self._head, seq, float(t), kind, payload)
        self.db.execute("INSERT INTO ledger(seq,t,recorded,kind,data,prev,hash) VALUES(?,?,?,?,?,?,?)",
                        (seq, float(t), time.time(), kind, payload, self._head, h))
        self._seq, self._head = seq, h

    def log(self, kind: str, t: float, data: dict) -> None:
        with self.lock:
            self._append(kind, t, data)

    def verify_ledger(self, upto: int | None = None) -> dict:
        """Recompute the whole chain. Returns ok/records/head/first_bad."""
        with self.lock:
            rows = self.db.execute("SELECT seq,t,kind,data,prev,hash FROM ledger ORDER BY seq").fetchall()
        prev = GENESIS
        expected_seq = 1
        for seq, t, kind, data, p, h in rows:
            if upto is not None and seq > upto:
                break
            if seq != expected_seq or p != prev or entry_hash(prev, seq, t, kind, data) != h:
                return {"ok": False, "records": seq - 1, "head": prev, "first_bad": seq}
            prev, expected_seq = h, seq + 1
        return {"ok": True, "records": expected_seq - 1, "head": prev, "first_bad": None}

    def ledger_window(self, t0: float, t1: float) -> list[dict]:
        with self.lock:
            cur = self.db.execute("SELECT seq,t,recorded,kind,data,prev,hash FROM ledger WHERE t BETWEEN ? AND ? "
                                  "ORDER BY seq", (t0, t1))
            cols = [c[0] for c in cur.description]
            return [dict(zip(cols, r)) for r in cur.fetchall()]

    # -- events ----------------------------------------------------------------
    def packet(self, p: Packet) -> None:
        with self.lock:
            self.db.execute(
                "INSERT INTO packets(t,monitor,zone,freq_mhz,rssi_dbfs,modulation,unit_us,length,repeats,fingerprint,symbols)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (p.t, p.monitor, p.zone, p.freq_hz / 1e6, p.rssi_dbfs, p.modulation, p.unit_us,
                 p.length, p.repeats, p.fingerprint, ",".join(map(str, p.symbols))))
            self._append("packet", p.t, {**p.summary(), "symbols": list(p.symbols)})

    def detection(self, d: Detection, incident_id: int | None) -> None:
        with self.lock:
            self.db.execute(
                "INSERT INTO detections(incident_id,t,kind,severity,monitor,zone,message,details)"
                " VALUES(?,?,?,?,?,?,?,?)",
                (incident_id, d.t, d.kind, d.severity.label(), d.monitor, d.zone, d.message,
                 json.dumps(d.details, default=str)))
            self._append("detection", d.t, {**d.to_dict(), "incident_id": incident_id})

    def incident(self, inc: Incident, t: float | None = None) -> None:
        with self.lock:
            self.db.execute(
                "INSERT INTO incidents(id,opened,updated,severity,title,zone,kinds,acknowledged_by,acknowledged_at,"
                "case_number,verdict,verdict_by,verdict_at,drill) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(id) DO UPDATE SET updated=excluded.updated, severity=excluded.severity,"
                " title=excluded.title, zone=excluded.zone, kinds=excluded.kinds,"
                " acknowledged_by=excluded.acknowledged_by, acknowledged_at=excluded.acknowledged_at,"
                " case_number=COALESCE(incidents.case_number, excluded.case_number),"
                " verdict=excluded.verdict, verdict_by=excluded.verdict_by, verdict_at=excluded.verdict_at",
                (inc.id, inc.opened, inc.updated, inc.severity.label(), inc.title, inc.zone,
                 ",".join(sorted(inc.kinds)), inc.acknowledged_by, inc.acknowledged_at,
                 inc.case_number, inc.verdict, inc.verdict_by, inc.verdict_at,
                 json.dumps(inc.drill, default=str) if inc.drill else None))
            self._append("incident", t if t is not None else inc.updated,
                         inc.to_dict(with_detections=False))

    # -- case numbers ------------------------------------------------------------
    def next_case_number(self, day: str) -> str:
        """YYYYMMDD for the first incident of the day, then YYYYMMDD-2, -3 ..."""
        with self.lock:
            n = self.db.execute("SELECT COUNT(*) FROM incidents WHERE case_number = ? OR case_number LIKE ?",
                                (day, f"{day}-%")).fetchone()[0]
        return day if n == 0 else f"{day}-{n + 1}"

    # -- queries -------------------------------------------------------------------
    def max_incident_id(self) -> int:
        with self.lock:
            row = self.db.execute("SELECT MAX(id) FROM incidents").fetchone()
        return int(row[0] or 0)

    def commit(self) -> None:
        with self.lock:
            self.db.commit()

    def _rows(self, sql: str, args=()) -> list[dict]:
        with self.lock:
            cur = self.db.execute(sql, args)
            cols = [c[0] for c in cur.description]
            return [dict(zip(cols, r)) for r in cur.fetchall()]

    def recent_incidents(self, limit: int = 100) -> list[dict]:
        return self._rows("SELECT * FROM incidents ORDER BY updated DESC LIMIT ?", (limit,))

    def get_incident(self, incident_id: int) -> dict | None:
        rows = self._rows("SELECT * FROM incidents WHERE id = ?", (incident_id,))
        return rows[0] if rows else None

    def incident_detections(self, incident_id: int) -> list[dict]:
        return self._rows("SELECT * FROM detections WHERE incident_id = ? ORDER BY t, id", (incident_id,))

    def packets_between(self, t0: float, t1: float) -> list[dict]:
        return self._rows("SELECT * FROM packets WHERE t BETWEEN ? AND ? ORDER BY t, id", (t0, t1))

    def verdict_counts(self, since: float, until: float = 9e12) -> dict:
        rows = self._rows("SELECT verdict, COUNT(*) AS n FROM incidents WHERE opened >= ? AND opened < ? "
                          "AND drill IS NULL GROUP BY verdict", (since, until))
        return {r["verdict"] or "unreviewed": r["n"] for r in rows}

    # -- monitoring coverage (monthly report) --------------------------------------
    def heartbeat(self, t: float, monitor: str, online: bool) -> None:
        with self.lock:
            self.db.execute("INSERT INTO heartbeats(t, monitor, online) VALUES(?,?,?)", (t, monitor, int(online)))
            self.db.commit()

    def heartbeats_between(self, t0: float, t1: float) -> list[dict]:
        return self._rows("SELECT t, monitor, online FROM heartbeats WHERE t >= ? AND t < ? ORDER BY t", (t0, t1))

    def incidents_between(self, t0: float, t1: float) -> list[dict]:
        return self._rows("SELECT * FROM incidents WHERE opened >= ? AND opened < ? ORDER BY opened", (t0, t1))

    def detections_between(self, t0: float, t1: float, kinds: tuple[str, ...]) -> list[dict]:
        q = ",".join("?" * len(kinds))
        return self._rows(f"SELECT * FROM detections WHERE t >= ? AND t < ? AND kind IN ({q}) ORDER BY t",
                          (t0, t1, *kinds))

    def ledger_range(self, t0: float, t1: float) -> dict:
        with self.lock:
            row = self.db.execute("SELECT MIN(seq), MAX(seq), COUNT(*) FROM ledger WHERE t >= ? AND t < ?",
                                  (t0, t1)).fetchone()
        return {"first": row[0], "last": row[1], "count": row[2]}

    def close(self) -> None:
        with self.lock:
            self.db.commit()
            self.db.close()
