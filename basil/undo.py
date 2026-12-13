"""Undo the last thing: "undo" reverses Basil's last reversible action.

Every reversible action Basil takes (a light, the house mode, the thermostat, a protocol's lights and mode, a
reminder or timer he set or cancelled, an open loop he closed or added) leaves one row in ``undo_journal`` with
the inverse as plain data. ``undo()`` takes the newest row that is still pending and inside the window, and
runs its inverse.

Safety: an inverse can never unlock a door, disarm anything or open the garage. Locking and closing are
recorded as *not undoable* entries, so "undo" right after "lock the front door" says so instead of skipping
back to an older action, and points the user at the normal confirmation gate. ``_house_inverse`` drops any lock or
garage part of a house change, and ``_run_house`` refuses lock and garage keys outright, so even a forged row
can't open anything (``tests/test_undo.py`` pins this).
"""
from __future__ import annotations

import json
import re
import time
from typing import Any, Awaitable, Callable

from .hal.offline import NotResponding, not_responding

SCHEMA = """
CREATE TABLE IF NOT EXISTS undo_journal(
    id INTEGER PRIMARY KEY,
    ts REAL NOT NULL,
    kind TEXT NOT NULL,                 -- house | reminder_cancel | reminder_restore | loop_reopen | loop_drop | blocked
    label TEXT NOT NULL,
    inverse TEXT NOT NULL DEFAULT '{}',
    source TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending'  -- pending | undone | failed
);
"""
WINDOW_S = 6 * 3600          # older than this, "undo" would surprise more than help
KEEP = 50                    # journal rows kept
KINDS = ("house", "reminder_cancel", "reminder_restore", "loop_reopen", "loop_drop", "blocked")
_UNDO_PHRASES = {"undo", "undo that", "undo it", "undo the last thing", "undo last", "undo the last one",
                 "undo what you just did", "take that back", "reverse that", "put it back", "put it back how it was",
                 "never mind undo that", "nevermind undo that", "scratch that undo it"}


def is_undo_request(text: str) -> bool:
    """'Basil, undo that' / 'undo' / 'put it back': handled offline, no model call."""
    norm = re.sub(r"[^a-z' ]+", " ", (text or "").lower()).strip()
    norm = re.sub(r"\s+", " ", norm)
    norm = re.sub(r"^(?:hey |ok |okay )?(?:basil|bazil|bahzil|bazel) ", "", norm)
    norm = re.sub(r" please$", "", re.sub(r"^please ", "", norm))
    return norm in _UNDO_PHRASES


def _light_view(light: dict[str, Any]) -> dict[str, Any]:
    return {"on": bool(light.get("on")), "brightness": light.get("brightness"), "color": light.get("color")}


def _house_inverse(before: dict[str, Any], after: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """What to set to get from ``after`` back to ``before`` (lights, mode, thermostat), plus the parts that
    changed but must not be reversed automatically (a lock that locked, a garage that closed)."""
    inverse: dict[str, Any] = {}
    lights = {}
    for room, r in (before.get("rooms") or {}).items():
        was = _light_view(r.get("light") or {})
        now = _light_view(((after.get("rooms") or {}).get(room) or {}).get("light") or {})
        if was != now:
            lights[room] = was
    if lights:
        inverse["lights"] = lights
    if before.get("mode") and before.get("mode") != after.get("mode"):
        inverse["mode"] = before["mode"]
    t0, t1 = before.get("thermostat") or {}, after.get("thermostat") or {}
    thermo = {k: t0.get(k) for k in ("target_f", "mode") if t0.get(k) is not None and t0.get(k) != t1.get(k)}
    if thermo:
        inverse["thermostat"] = thermo
    held, relock = [], []
    for door, d in (before.get("locks") or {}).items():
        now_locked = ((after.get("locks") or {}).get(door) or {}).get("locked")
        if d.get("locked") is False and now_locked:
            held.append(f"the {door} door locked")
        elif d.get("locked") and now_locked is False:
            relock.append(door)  # undoing an unlock only ever locks again: always safe
    if relock:
        inverse["relock"] = relock
    was_open, now_open = (before.get("garage") or {}).get("open"), (after.get("garage") or {}).get("open")
    if was_open and now_open is False:
        held.append("the garage closed")
    elif was_open is False and now_open:
        inverse["reclose"] = True
    return inverse, held


def _expect(after: dict[str, Any], asks: list[tuple[str, str, dict[str, Any]]]) -> list[str]:
    """Count what was asked as the new state, since the house may not report it yet. A lock or garage asked
    to secure is never counted as secured: unless the house already says so, it's returned as left alone."""
    left = []
    for kind, key, want in asks:
        if kind == "light" and key in (after.get("rooms") or {}):
            after["rooms"][key]["light"] = {**(after["rooms"][key].get("light") or {}), **want}
        elif kind == "switch" and key in (after.get("switches") or {}):
            after["switches"][key] = {**after["switches"][key], **want}
        elif kind == "thermostat":
            after["thermostat"] = {**(after.get("thermostat") or {}), **want}
        elif kind == "mode":
            after["mode"] = want["mode"]
        elif kind == "lock" and key in (after.get("locks") or {}):
            if not want["locked"]:
                after["locks"][key] = {**after["locks"][key], "locked": False}  # undo locks it again
            elif after["locks"][key].get("locked") is not True:
                left.append(f"the {key} door as it is")
        elif kind == "garage":
            if want["open"]:
                after["garage"] = {**(after.get("garage") or {}), "open": True}  # undo closes it again
            elif (after.get("garage") or {}).get("open") is not False:
                left.append("the garage as it is")
    return left


def describe_inverse(inv: dict[str, Any]) -> str:
    parts = []
    for room, light in (inv.get("lights") or {}).items():
        name = room.replace("_", " ")
        parts.append(f"{name} light back {'on' if light['on'] else 'off'}")
    if inv.get("mode"):
        parts.append(f"house back to {inv['mode']} mode")
    th = inv.get("thermostat") or {}
    if th.get("target_f") is not None:
        parts.append(f"thermostat back to {round(float(th['target_f']))}°F")
    elif th.get("mode"):
        parts.append(f"thermostat back to {th['mode']}")
    for door in inv.get("relock") or []:
        parts.append(f"{door} door locked again")
    if inv.get("reclose"):
        parts.append("garage closed again")
    if len(parts) > 3:
        return ", ".join(parts[:3]) + f" and {len(parts) - 3} more"
    return ", ".join(parts)


class UndoJournal:
    def __init__(self, db: Any, bus: Any = None, home: Any = None, reminders: Any = None, loops: Any = None,
                 time_fn: Callable[[], float] = time.time) -> None:
        self.db = db
        self.bus = bus
        self.home = home
        self.reminders = reminders
        self.loops = loops
        self._time = time_fn
        self.db.conn.executescript(SCHEMA)

    # ------------------------------------------------------------------ recording
    async def _emit(self, topic: str, data: dict[str, Any]) -> None:
        if self.bus is not None:
            await self.bus.publish(topic, data)

    async def record(self, kind: str, label: str, inverse: dict[str, Any] | None = None,
                     source: str = "") -> dict[str, Any]:
        if kind not in KINDS:
            raise ValueError(f"kind must be one of {KINDS}")
        cur = self.db.execute("INSERT INTO undo_journal(ts, kind, label, inverse, source) VALUES(?,?,?,?,?)",
                              (self._time(), kind, label[:200], json.dumps(inverse or {}), source[:20]))
        self.db.execute("DELETE FROM undo_journal WHERE id NOT IN (SELECT id FROM undo_journal ORDER BY id DESC "
                        "LIMIT ?)", (KEEP,))
        entry = self._row(int(cur.lastrowid))
        await self._emit("undo.recorded", {"id": entry["id"], "label": entry["label"], "undoable": kind != "blocked",
                                           "source": source})
        return entry

    async def snapshot(self) -> dict[str, Any] | None:
        if self.home is None:
            return None
        try:
            return await self.home.get_state()
        except Exception:  # noqa: BLE001  (HA unreachable: nothing to record, the action itself still runs)
            return None

    async def record_house(self, label: str, before: dict[str, Any] | None, source: str = "") -> dict[str, Any] | None:
        """Compare the house now with ``before`` and journal the way back. Nothing changed: nothing recorded."""
        if before is None:
            return None
        after = await self.snapshot()
        if after is None:
            return None
        left: list[str] = []
        if "asked_seq" in before and hasattr(self.home, "asked_since"):
            # shortcut: ``before`` can lag too, when the same device is asked twice before it reports once
            left = _expect(after, self.home.asked_since(before["asked_seq"]))
        inverse, held = _house_inverse(before, after)
        held += left
        if inverse:
            if held:
                inverse["held"] = held
            return await self.record("house", label, inverse, source)
        if held:
            return await self.record("blocked", label, {"held": held}, source)
        return None

    # ------------------------------------------------------------------ reading
    def _row(self, entry_id: int) -> dict[str, Any]:
        row = self.db.one("SELECT * FROM undo_journal WHERE id=?", (entry_id,))
        return self._fmt(row) if row else {}

    @staticmethod
    def _fmt(row: dict[str, Any]) -> dict[str, Any]:
        return {**row, "inverse": json.loads(row.get("inverse") or "{}")}

    def last(self) -> dict[str, Any] | None:
        """The newest pending entry inside the window, or None."""
        row = self.db.one("SELECT * FROM undo_journal WHERE status='pending' AND ts>=? ORDER BY id DESC LIMIT 1",
                          (self._time() - WINDOW_S,))
        return self._fmt(row) if row else None

    def peek(self) -> dict[str, Any]:
        entry = self.last()
        if entry is None:
            return {"available": False}
        return {"available": entry["kind"] != "blocked", "id": entry["id"], "label": entry["label"],
                "kind": entry["kind"], "age_min": round((self._time() - entry["ts"]) / 60)}

    # ------------------------------------------------------------------ undoing
    def pending(self, entry_id: int) -> dict[str, Any] | None:
        """One entry by id, only while it's still pending and inside the window (an "Undo?" button's target)."""
        row = self.db.one("SELECT * FROM undo_journal WHERE id=? AND status='pending' AND ts>=?",
                          (int(entry_id), self._time() - WINDOW_S))
        return self._fmt(row) if row else None

    async def undo(self, entry_id: int | None = None) -> dict[str, Any]:
        """Undo the newest pending entry, or one entry by id (the "Undo?" on an "I've taken the liberty" line)."""
        entry = self.last() if entry_id is None else self.pending(entry_id)
        if entry is None:
            return {"undone": False, "text": "Nothing recent to undo." if entry_id is None else
                    "That one can't be undone any more: it was already undone, or it's more than 6 hours old."}
        inv = entry["inverse"]
        if entry["kind"] == "blocked":
            return {"undone": False, "id": entry["id"], "label": entry["label"],
                    "text": f"The last thing was \"{entry['label']}\". Undoing that would mean unlocking or opening, "
                            "which never happens on an undo. If you want it, ask me to unlock or open it and confirm."}
        try:
            text = await self._run(entry["kind"], inv, entry["label"])
        except Exception as exc:  # noqa: BLE001
            self.db.execute("UPDATE undo_journal SET status='failed' WHERE id=?", (entry["id"],))
            return {"undone": False, "id": entry["id"], "label": entry["label"],
                    "text": f"I couldn't undo \"{entry['label']}\": {exc}"}
        self.db.execute("UPDATE undo_journal SET status='undone' WHERE id=?", (entry["id"],))
        await self._emit("undo.done", {"id": entry["id"], "label": entry["label"]})
        return {"undone": True, "id": entry["id"], "label": entry["label"], "text": text}

    async def _run(self, kind: str, inv: dict[str, Any], label: str) -> str:
        if kind == "house":
            return await self._run_house(inv)
        if kind == "reminder_cancel":
            if self.reminders is None or not self.reminders.cancel(int(inv["id"])):
                raise RuntimeError("that reminder has already fired or was cancelled")
            return f"Done. I cancelled the {inv.get('what', 'reminder')}."
        if kind == "reminder_restore":
            if self.reminders is None:
                raise RuntimeError("reminders aren't running")
            row = self.reminders.get(int(inv["id"]))
            if row is None or row["status"] != "cancelled":
                raise RuntimeError("that reminder isn't cancelled any more")
            if row["due_at"] <= self._time():
                raise RuntimeError("its time has already passed")
            self.reminders.db.execute("UPDATE reminders SET status='pending' WHERE id=? AND status='cancelled'",
                                      (int(inv["id"]),))
            return f"Done. \"{row['text']}\" is back on."
        if kind == "loop_reopen":
            loop = self._loop(inv)
            self.loops.db.execute("UPDATE open_loops SET status='open', closed_at=NULL, updated_at=? WHERE id=?",
                                  (self._time(), int(inv["id"])))
            await self._emit("loops.changed", {"loop": self.loops.get(int(inv["id"])), "change": "reopened"})
            return f"Done. \"{loop['what']}\" is open again."
        if kind == "loop_drop":
            loop = self._loop(inv)
            await self.loops.close(int(inv["id"]), "dropped")
            return f"Done. I stopped tracking \"{loop['what']}\"."
        raise RuntimeError(f"don't know how to undo {kind}")

    def _loop(self, inv: dict[str, Any]) -> dict[str, Any]:
        loop = self.loops.get(int(inv["id"])) if self.loops is not None else None
        if loop is None:
            raise RuntimeError("that loop is gone")
        return loop

    async def _run_house(self, inv: dict[str, Any]) -> str:
        if self.home is None:
            raise RuntimeError("the house isn't connected")
        if any(k in inv for k in ("locks", "lock", "garage", "door", "alarm")):
            raise RuntimeError("an undo never unlocks, opens or disarms anything")
        silent: list[str] = []
        for room, light in (inv.get("lights") or {}).items():
            try:
                if light.get("on"):
                    await self.home.set_light(room, True, light.get("brightness"), light.get("color"), source="undo")
                else:
                    await self.home.set_light(room, False, source="undo")
            except NotResponding:  # one dead bulb never stops the rest of the undo
                silent.append(room)
        if silent:
            inv = {**inv, "lights": {r: light for r, light in inv["lights"].items() if r not in silent}}
            if not describe_inverse(inv):
                raise NotResponding(not_responding(silent).strip())
        if inv.get("mode"):
            await self.home.set_house_mode(inv["mode"], source="undo")
        th = inv.get("thermostat") or {}
        if th:
            await self.home.set_thermostat(th.get("target_f"), th.get("mode"), source="undo")
        for door in inv.get("relock") or []:  # securing only: an undo can lock and close, never the reverse
            await self.home.set_lock(str(door), True, source="undo")
        if inv.get("reclose") is True:
            await self.home.set_garage(False, source="undo")
        text = f"Done. I put the {describe_inverse(inv)}." if describe_inverse(inv) else "Done."
        text += not_responding(silent)
        if inv.get("held"):
            text += f" I left {' and '.join(inv['held'])}."
        return text


def register_undo_tools(registry: Any, journal: UndoJournal) -> None:
    from .security import PERSON_SOURCES
    from .skills.registry import Tool, obj_schema

    async def undo_last(a: dict[str, Any], c: Any) -> Any:
        if getattr(c, "source", "") not in PERSON_SOURCES:
            return {"undone": False, "text": "Only the user can ask for an undo."}
        return await journal.undo()

    async def last_action(a: dict[str, Any], c: Any) -> Any:
        return journal.peek()

    registry.register(Tool(
        "undo_last", "Reverse Basil's last reversible action (a light, the house mode, the thermostat, a protocol's "
        "lights, a reminder or timer, a closed or added open loop) when the user says 'undo that' or 'put it back'. "
        "It never unlocks, opens or disarms anything; say its text as the answer.",
        obj_schema({}, []), undo_last, category="house", skill_callable=False))
    registry.register(Tool(
        "last_undoable", "What 'undo' would reverse right now, without doing it.",
        obj_schema({}, []), last_action, category="house", skill_callable=False))
