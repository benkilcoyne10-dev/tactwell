"""Gym mode for Acme Coaching.

When the garage gym's motion sensor fires during a booked client slot on the calendar,
Basil starts a session timer and logs it. The session ends after the gym has been still
for ``BASIL_GYM_IDLE_MINUTES``, once the slot is over (plus a grace period), or by hand.
"""
from __future__ import annotations

import asyncio
import logging
import re
from datetime import datetime, timedelta
from typing import Any

from ..clock import Clock
from ..db import Database
from ..events import Event, EventBus
from ..skills.registry import Tool, ToolContext, ToolRegistry, obj_schema

log = logging.getLogger(__name__)

END_GRACE_MIN = 15
START_GRACE_MIN = 15


def client_from_title(title: str) -> str:
    """'PT session: Alex M.' -> 'Alex M.'; 'Training with Brady' -> 'Brady'."""
    text = title.strip()
    if ":" in text:
        name = text.split(":", 1)[1]
    else:
        match = re.search(r"\b(?:with|for)\s+(.+)$", text, re.IGNORECASE)
        name = match.group(1) if match else text
    name = re.sub(r"\((?:[^)]*)\)", "", name).strip(" -–")
    return name or text


class GymMode:
    def __init__(self, db: Database, bus: EventBus, clock: Clock, google: Any, room: str = "gym",
                 keywords: tuple[str, ...] = ("session", "training", "client", "pt ", "coaching"),
                 idle_minutes: int = 15) -> None:
        self.db = db
        self.bus = bus
        self.clock = clock
        self.google = google
        self.room = room
        self.keywords = tuple(k.lower() for k in keywords)
        self.idle_minutes = idle_minutes
        self._unsubs = []
        self._task: asyncio.Task[Any] | None = None

    # ------------------------------------------------------------------ wiring
    def attach(self) -> None:
        self._unsubs.append(self.bus.subscribe("sensor.motion", self._on_motion))
        self._unsubs.append(self.bus.subscribe("clock.tick", self._on_tick))

    def start(self, interval: float = 30.0) -> None:
        if not self._unsubs:  # the app attaches first: attaching again handled every motion twice
            self.attach()

        async def loop() -> None:
            while True:
                await asyncio.sleep(interval)
                try:
                    await self.check()
                except Exception:  # noqa: BLE001
                    log.exception("gym check failed")

        self._task = asyncio.get_running_loop().create_task(loop(), name="gym-mode")

    async def stop(self) -> None:
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        if self._task:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)

    async def _on_tick(self, event: Event) -> None:
        await self.check()

    async def _on_motion(self, event: Event) -> None:
        if event.data.get("room") != self.room or not event.data.get("active"):
            return
        await self.handle_motion()

    # ------------------------------------------------------------------ logic
    def is_client_event(self, event: dict[str, Any]) -> bool:
        title = str(event.get("title") or "").strip().lower()
        for k in (k.strip() for k in self.keywords):
            if not re.search(rf"\b{re.escape(k)}s?\b", title):
                continue
            # "session", "training" and "pt" are the user's own workouts too: a client one names who ("with X", "PT: X")
            if k not in ("session", "training", "pt") or re.search(r"\bwith\s+\S|^(?:pt\b[^:]*|session):\s*\S", title):
                return True
        return False

    def active(self) -> dict[str, Any] | None:
        row = self.db.one("SELECT * FROM gym_sessions WHERE status='active' ORDER BY id DESC LIMIT 1")
        return self._fmt(row) if row else None

    async def handle_motion(self) -> dict[str, Any] | None:
        now = self.clock.now()
        current = self.active()
        if current is not None:
            if not await self._next_slot_started(current, now):
                self.db.execute("UPDATE gym_sessions SET last_motion=? WHERE id=?", (now.timestamp(), current["id"]))
                return None
            await self.end(current["id"], "slot_over", current["scheduled_end"])
        if self.google is None:
            return None
        events = [e for e in await self.google.events_now(now, START_GRACE_MIN) if self.is_client_event(e)]
        if not events:
            await self.bus.publish("gym.motion_unbooked", {"ts": now.timestamp()})
            return None
        # the slot that is running now, before one that ended or hasn't begun (both inside the grace)
        event = next((e for e in events if datetime.fromisoformat(e["start"]) <= now
                      < datetime.fromisoformat(e["end"])), events[0])
        already = self.db.one("SELECT id FROM gym_sessions WHERE event_id=?", (event["id"],))
        if already is not None:
            # This slot already had a session that ended; resume it rather than double-logging.
            self.db.execute("UPDATE gym_sessions SET status='active', ended_at=NULL, end_reason=NULL, last_motion=? "
                            "WHERE id=?", (now.timestamp(), already["id"]))
            session = self.get(already["id"])
            await self.bus.publish("gym.session_resumed", {"session": session})
            return session
        cursor = self.db.execute(
            "INSERT INTO gym_sessions(client, event_id, event_title, scheduled_start, scheduled_end, started_at, "
            "last_motion, status) VALUES(?,?,?,?,?,?,?, 'active')",
            (client_from_title(event["title"]), event["id"], event["title"],
             datetime.fromisoformat(event["start"]).timestamp(), datetime.fromisoformat(event["end"]).timestamp(),
             now.timestamp(), now.timestamp()))
        session = self.get(int(cursor.lastrowid))
        await self.bus.publish("gym.session_started", {"session": session})
        return session

    async def _next_slot_started(self, current: dict[str, Any], now: datetime) -> bool:
        """Back-to-back clients: past this slot's end, and another client's slot has begun."""
        if self.google is None or not current["scheduled_end"] or now.timestamp() < current["scheduled_end"]:
            return False
        return any(self.is_client_event(e) and e["id"] != current["event_id"]
                   and datetime.fromisoformat(e["start"]) <= now < datetime.fromisoformat(e["end"])
                   for e in await self.google.events_now(now, START_GRACE_MIN))

    async def check(self) -> list[dict[str, Any]]:
        current = self.active()
        if current is None:
            return []
        now = self.clock.now().timestamp()
        reason = None
        ended_at = now
        if current["last_motion"] and now - current["last_motion"] >= self.idle_minutes * 60:
            reason, ended_at = "idle", current["last_motion"] + 60
        elif current["scheduled_end"] and now >= current["scheduled_end"] + END_GRACE_MIN * 60:
            reason = "slot_over"
            ended_at = min(now, max(current["last_motion"] or now, current["scheduled_end"]))
        if reason is None:
            return []
        return [await self.end(current["id"], reason, ended_at)]

    async def end(self, session_id: int | None = None, reason: str = "manual",
                  ended_at: float | None = None) -> dict[str, Any]:
        row = self.get(session_id) if session_id is not None else self.active()
        if row is None:
            raise KeyError("no active gym session")
        if row["status"] != "active":
            return row
        ended = ended_at if ended_at is not None else self.clock.now().timestamp()
        ended = max(ended, row["started_at"])
        self.db.execute("UPDATE gym_sessions SET status='completed', ended_at=?, end_reason=? WHERE id=?",
                        (ended, reason, row["id"]))
        session = self.get(row["id"])
        await self.bus.publish("gym.session_ended", {"session": session})
        return session  # type: ignore[return-value]

    async def start_manual(self, client: str, notes: str = "") -> dict[str, Any]:
        if self.active() is not None:
            raise ValueError("a session is already running")
        now = self.clock.now().timestamp()
        cursor = self.db.execute(
            "INSERT INTO gym_sessions(client, event_title, started_at, last_motion, status, notes) "
            "VALUES(?,?,?,?, 'active', ?)", (client, "manual", now, now, notes))
        session = self.get(int(cursor.lastrowid))
        await self.bus.publish("gym.session_started", {"session": session})
        return session  # type: ignore[return-value]

    def add_note(self, session_id: int, note: str) -> dict[str, Any]:
        row = self.get(session_id)
        if row is None:
            raise KeyError(f"no session {session_id}")
        notes = (row["notes"] + "\n" if row["notes"] else "") + note
        self.db.execute("UPDATE gym_sessions SET notes=? WHERE id=?", (notes, session_id))
        return self.get(session_id)  # type: ignore[return-value]

    def get(self, session_id: int) -> dict[str, Any] | None:
        row = self.db.one("SELECT * FROM gym_sessions WHERE id=?", (session_id,))
        return self._fmt(row) if row else None

    def _fmt(self, row: dict[str, Any]) -> dict[str, Any]:
        end = row["ended_at"] or self.clock.now().timestamp()
        tz = self.clock.now().tzinfo
        return {**row,
                "duration_min": round((end - row["started_at"]) / 60, 1),
                "started": datetime.fromtimestamp(row["started_at"], tz).isoformat(timespec="minutes"),
                "ended": datetime.fromtimestamp(row["ended_at"], tz).isoformat(timespec="minutes")
                if row["ended_at"] else None}

    def list(self, days: int = 30, client: str | None = None) -> list[dict[str, Any]]:
        since = (self.clock.now() - timedelta(days=days)).timestamp()
        if client:
            rows = self.db.query("SELECT * FROM gym_sessions WHERE started_at>=? AND client LIKE ? ORDER BY started_at DESC",
                                 (since, f"%{client}%"))
        else:
            rows = self.db.query("SELECT * FROM gym_sessions WHERE started_at>=? ORDER BY started_at DESC", (since,))
        return [self._fmt(r) for r in rows]

    def stats(self, days: int = 30) -> dict[str, Any]:
        sessions = [s for s in self.list(days) if s["status"] == "completed"]
        by_client: dict[str, dict[str, float]] = {}
        for s in sessions:
            entry = by_client.setdefault(s["client"], {"sessions": 0, "minutes": 0.0})
            entry["sessions"] += 1
            entry["minutes"] += s["duration_min"]
        return {"days": days, "sessions": len(sessions),
                "minutes": round(sum(s["duration_min"] for s in sessions), 1), "by_client": by_client}


def register_gym_tools(registry: ToolRegistry, gym: GymMode) -> None:
    async def gym_sessions(a: dict[str, Any], c: ToolContext) -> Any:
        active = gym.active()
        return {"active": gym.get(active["id"]) if active else None,
                "sessions": gym.list(int(a.get("days", 30)), a.get("client")), "stats": gym.stats(int(a.get("days", 30)))}

    async def end_gym_session(a: dict[str, Any], c: ToolContext) -> Any:
        return await gym.end(a.get("id"), "manual")

    async def start_gym_session(a: dict[str, Any], c: ToolContext) -> Any:
        return await gym.start_manual(a["client"], a.get("notes", ""))

    async def note_gym_session(a: dict[str, Any], c: ToolContext) -> Any:
        return gym.add_note(int(a["id"]), a["note"])

    specs = [
        ("gym_sessions", "Acme Coaching garage-gym sessions: the active one, recent ones and totals.",
         obj_schema({"days": {"type": "integer", "minimum": 1, "maximum": 365}, "client": {"type": "string"}}),
         gym_sessions),
        ("end_gym_session", "End the running gym session (or one by id).",
         obj_schema({"id": {"type": "integer"}}), end_gym_session),
        ("start_gym_session", "Start a gym session by hand for a client.",
         obj_schema({"client": {"type": "string", "minLength": 1}, "notes": {"type": "string"}}, ["client"]),
         start_gym_session),
        ("note_gym_session", "Add a note to a gym session.",
         obj_schema({"id": {"type": "integer"}, "note": {"type": "string", "minLength": 1}}, ["id", "note"]),
         note_gym_session),
    ]
    for name, description, schema, handler in specs:
        registry.register(Tool(name, description, schema, handler, category="gym"))
