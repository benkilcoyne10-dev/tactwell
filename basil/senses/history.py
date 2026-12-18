"""The event history: motion, doors, lights, plugs, the PC in use or idle, and the phone home or away.

Only changes are kept, with the time and whether a person or an automation made them. Nothing about locks, the
garage, the alarm or cameras is ever written. It stays in the app's own database for ``KEEP_DAYS`` days.
"""
from __future__ import annotations

import re
from typing import Any, Mapping

from ..automations.rule import NEVER

KEEP_DAYS = 60
MAX_ROWS = 200_000
SQL = """
CREATE TABLE IF NOT EXISTS sense_events(
    id INTEGER PRIMARY KEY AUTOINCREMENT, at REAL NOT NULL, kind TEXT NOT NULL, key TEXT NOT NULL,
    state TEXT NOT NULL, by TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS sense_events_at ON sense_events(at);
"""
# who made a change: a person, an undo (a person taking something back), or the app's and the house's own automations
HOUSE = frozenset({"home_assistant", "simulator"})  # reported by the house: a wall switch, its own app
PEOPLE = frozenset({"chat", "voice", "hud", "hud_button", "user", "cli"})
PRETEND = frozenset({"scenario", "demo"})  # demo buttons are not how anyone lives


def maker(source: str) -> str:
    if source == "undo":
        return "undo"
    return "person" if source in PEOPLE or source in HOUSE else "app"


# the same words inside a longer one, as names often run them together: "frontdoorlock", "SmartLock", "garagedoor"
INSIDE = re.compile(r"(?<![bcf])lock|garage|alarm|camera|siren|deadbolt|doorbell", re.I)


def forbidden(key: str, name: str = "") -> bool:
    """A contact sensor or plug that belongs to a lock, the garage, the alarm or a camera."""
    text = f"{key} {name}".replace("_", " ")
    return bool(NEVER.search(text) or INSIDE.search(text))


def read(data: Mapping[str, Any]) -> tuple[str, str, str] | None:
    """A ``device.changed`` payload as (kind, key, state), or None for anything senses never keeps. "lost" is a
    device that can't be read: it is not a change anybody made."""
    kind, key, state = str(data.get("kind") or ""), str(data.get("id") or ""), data.get("state")
    if not key or not isinstance(state, Mapping):
        return None
    if kind == "light" and "on" in state:
        return kind, key, "lost" if state.get("unreachable") else "on" if state["on"] else "off"
    if kind == "motion" and "motion" in state:
        return kind, key, "lost" if state.get("unreadable") else "on" if state["motion"] else "off"
    if kind in ("door", "switch") and forbidden(key, str(state.get("name") or "")):
        return None
    if kind == "door":
        is_open = state.get("open")
        return kind, key, "open" if is_open is True else "closed" if is_open is False else "lost"
    if kind == "switch" and "on" in state:
        return kind, key, "on" if state["on"] else "off"
    if kind == "pc" and "active" in state:
        return kind, "pc", "active" if state["active"] else "idle"
    return None


class History:
    def __init__(self, db: Any) -> None:
        self.db = db
        db.conn.executescript(SQL)
        self._last: dict[tuple[str, str], str] = {}

    def add(self, at: float, kind: str, key: str, state: str, by: str = "") -> bool:
        """Keep a change. The same state reported again is not one."""
        if self._last.get((kind, key)) == state:
            return False
        self._last[(kind, key)] = state
        self.db.execute("INSERT INTO sense_events(at, kind, key, state, by) VALUES(?,?,?,?,?)",
                        (at, kind, key, state, by))
        return True

    def gap(self, start: float, end: float) -> None:
        """A stretch when nothing was being recorded: the app was off, or the house couldn't be reached."""
        for at, state in ((start, "start"), (end, "end")):
            self.db.execute("INSERT INTO sense_events(at, kind, key, state) VALUES(?,?,?,?)", (at, "gap", "house", state))
        self._last.clear()  # what changed in between is how things are now, not something that just happened

    def since(self, at: float) -> list[dict[str, Any]]:
        return list(self.db.query("SELECT at, kind, key, state, by FROM sense_events WHERE at>=? ORDER BY at, id", (at,)))

    def prune(self, now: float) -> None:
        self.db.execute("DELETE FROM sense_events WHERE at<?", (now - KEEP_DAYS * 86400,))
        self.db.execute("DELETE FROM sense_events WHERE id <= (SELECT MAX(id) FROM sense_events) - ?", (MAX_ROWS,))

    def kept(self) -> dict[str, Any]:
        row = self.db.one("SELECT COUNT(*) AS n, MIN(at) AS lo, MAX(at) AS hi FROM sense_events") or {}
        lo, hi = row.get("lo"), row.get("hi")
        return {"events": int(row.get("n") or 0), "since": lo, "days": round((hi - lo) / 86400, 1) if lo else 0.0}
