"""Gate audit trail: every unlock/open request, confirmation, refusal, cancel and expiry, kept in SQLite.

The confirmation gate (security.ConfirmationManager) reports each event through ``on_audit``; this stores it
with the time so the user can see who asked, from where, and why a request was refused. It records only: nothing
here can approve, block or replay an action. Rows older than 90 days are pruned on write.
"""
from __future__ import annotations

import time
from typing import Any

from . import chainlog

SCHEMA = """
CREATE TABLE IF NOT EXISTS gate_log(
    id INTEGER PRIMARY KEY,
    ts REAL NOT NULL,
    event TEXT NOT NULL,
    action_id TEXT NOT NULL DEFAULT '',
    kind TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    session TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT '',
    reason TEXT NOT NULL DEFAULT '',
    chain TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS gate_log_ts ON gate_log(ts);
"""
EVENTS = ("requested", "confirmed", "refused", "cancelled", "expired")
KEEP_DAYS = 90


class GateLog:
    def __init__(self, db: Any, time_fn: Any = time.time) -> None:
        self.db = db
        self._time = time_fn
        self.db.conn.executescript(SCHEMA)

    def add(self, e: dict[str, Any]) -> None:
        event = str(e.get("event", ""))
        if event not in EVENTS:
            return
        now = self._time()
        chainlog.append(self.db, "gate_log", {
            "ts": now, "event": event, "action_id": str(e.get("id", ""))[:32], "kind": str(e.get("kind", ""))[:40],
            "description": str(e.get("description", ""))[:200], "session": str(e.get("session", ""))[:80],
            "source": str(e.get("source", ""))[:40], "reason": str(e.get("reason", ""))[:120]})
        chainlog.prune(self.db, "gate_log", now - KEEP_DAYS * 86400)

    def recent(self, days: int = 30, limit: int = 200) -> list[dict[str, Any]]:
        since = self._time() - max(1, min(days, KEEP_DAYS)) * 86400
        return self.db.query("SELECT ts, event, action_id, kind, description, session, source, reason FROM gate_log "
                             "WHERE ts >= ? ORDER BY ts DESC, id DESC LIMIT ?", (since, max(1, min(limit, 1000))))

    def summary(self, days: int = 30) -> dict[str, int]:
        out = {e: 0 for e in EVENTS}
        for r in self.recent(days, 1000):
            out[r["event"]] += 1
        return out
