"""Chief-of-staff state: a task board, an open-loops tracker and a notifications log.

Task states mirror how a good chief of staff reports: ``working`` (Basil is on it),
``waiting_on_you`` (one question, with a default), ``blocked`` (stuck on something
outside), ``done``, and ``parked`` (set aside by a clean slate: out of every list until the user asks
for it by state or moves it back to working).
"""
from __future__ import annotations

import time
from datetime import date, datetime
from typing import Any

from ..db import Database

TASK_STATES = ("working", "waiting_on_you", "blocked", "done", "parked")
LOOP_DIRECTIONS = ("i_owe", "owed_to_me")
LOOP_STATUSES = ("open", "closed", "dropped")


def _date(value: str) -> date | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value).date()
    except ValueError:
        return None


class TaskBoard:
    def __init__(self, db: Database, bus: Any = None, time_fn: Any = time.time) -> None:
        self.db = db
        self.bus = bus
        self._time = time_fn

    async def _emit(self, topic: str, data: dict[str, Any]) -> None:
        if self.bus is not None:
            await self.bus.publish(topic, data)

    def get(self, task_id: int) -> dict[str, Any] | None:
        return self.db.one("SELECT * FROM tasks WHERE id=?", (task_id,))

    async def add(self, title: str, state: str = "working", note: str = "", next_action: str = "",
                  due: str = "", question: str = "", default_answer: str = "", blocked_reason: str = "") -> dict[str, Any]:
        title = title.strip()
        if not title:
            raise ValueError("a task needs a title")
        self._check(state, question, default_answer, blocked_reason)
        now = self._time()
        cur = self.db.execute(
            "INSERT INTO tasks(title, state, note, question, default_answer, blocked_reason, next_action, due, "
            "created_at, updated_at, done_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (title, state, note, question, default_answer, blocked_reason, next_action, due, now, now,
             now if state == "done" else None))
        task = self.get(int(cur.lastrowid))
        await self._emit("tasks.changed", {"task": task, "change": "added"})
        return task  # type: ignore[return-value]

    @staticmethod
    def _check(state: str, question: str, default_answer: str, blocked_reason: str) -> None:
        if state not in TASK_STATES:
            raise ValueError(f"state must be one of {TASK_STATES}")
        if state == "waiting_on_you" and not question:
            raise ValueError("waiting_on_you needs the one question for the user")
        if state == "waiting_on_you" and not default_answer:
            raise ValueError("waiting_on_you needs a default answer, so a yes is all it takes")
        if state == "blocked" and not blocked_reason:
            raise ValueError("blocked needs a reason (what it's waiting on, or who to nudge)")

    async def update(self, task_id: int, **fields: Any) -> dict[str, Any]:
        task = self.get(task_id)
        if task is None:
            raise KeyError(f"no task {task_id}")
        allowed = {"title", "state", "note", "question", "default_answer", "blocked_reason", "next_action", "due"}
        changes = {k: v for k, v in fields.items() if k in allowed and v is not None}
        merged = {**task, **changes}
        if "state" in changes and changes["state"] != "waiting_on_you":
            merged.setdefault("question", "")
            if "question" not in changes:
                merged["question"] = ""
                merged["default_answer"] = ""
                changes.update(question="", default_answer="")
        if "state" in changes and changes["state"] != "blocked" and "blocked_reason" not in changes:
            merged["blocked_reason"] = ""
            changes["blocked_reason"] = ""
        self._check(merged["state"], merged["question"], merged["default_answer"], merged["blocked_reason"])
        changes["updated_at"] = self._time()
        if merged["state"] == "done" and task["state"] != "done":
            changes["done_at"] = self._time()
        elif merged["state"] != "done":
            changes["done_at"] = None
        sets = ", ".join(f"{k}=?" for k in changes)
        self.db.execute(f"UPDATE tasks SET {sets} WHERE id=?", (*changes.values(), task_id))
        task = self.get(task_id)
        await self._emit("tasks.changed", {"task": task, "change": "updated"})
        return task  # type: ignore[return-value]

    async def delete(self, task_id: int) -> bool:
        ok = self.db.execute("DELETE FROM tasks WHERE id=?", (task_id,)).rowcount > 0
        if ok:
            await self._emit("tasks.changed", {"id": task_id, "change": "deleted"})
        return ok

    def list(self, state: str | None = None, include_done: bool = False,
             include_parked: bool = False) -> list[dict[str, Any]]:
        if state:
            return self.db.query("SELECT * FROM tasks WHERE state=? ORDER BY updated_at DESC", (state,))
        hidden = ([] if include_done else ["'done'"]) + ([] if include_parked else ["'parked'"])
        where = f"WHERE state NOT IN ({', '.join(hidden)})" if hidden else ""
        order = ("CASE state WHEN 'waiting_on_you' THEN 0 WHEN 'blocked' THEN 1 WHEN 'working' THEN 2 ELSE 3 END, "
                 "CASE WHEN due='' THEN 1 ELSE 0 END, due, updated_at DESC")
        return self.db.query(f"SELECT * FROM tasks {where} ORDER BY {order}")

    def needs_you(self) -> list[dict[str, Any]]:
        return self.list("waiting_on_you")

    def counts(self) -> dict[str, int]:
        rows = self.db.query("SELECT state, COUNT(*) AS n FROM tasks GROUP BY state")
        return {s: next((r["n"] for r in rows if r["state"] == s), 0) for s in TASK_STATES}


class OpenLoops:
    """Promises in flight: what he owes people and what people owe him."""

    def __init__(self, db: Database, bus: Any = None, time_fn: Any = time.time) -> None:
        self.db = db
        self.bus = bus
        self._time = time_fn

    async def _emit(self, data: dict[str, Any]) -> None:
        if self.bus is not None:
            await self.bus.publish("loops.changed", data)

    def get(self, loop_id: int) -> dict[str, Any] | None:
        return self.db.one("SELECT * FROM open_loops WHERE id=?", (loop_id,))

    async def add(self, what: str, who: str = "", direction: str = "i_owe", due: str = "",
                  hard: bool = False) -> dict[str, Any]:
        if not what.strip():
            raise ValueError("say what the loop is")
        if direction not in LOOP_DIRECTIONS:
            raise ValueError(f"direction must be one of {LOOP_DIRECTIONS}")
        if due and _date(due) is None:
            raise ValueError("due must be a date like 2026-12-03")
        now = self._time()
        cur = self.db.execute("INSERT INTO open_loops(what, who, direction, due, hard, created_at, updated_at) "
                              "VALUES(?,?,?,?,?,?,?)",
                              (what.strip(), who.strip(), direction, due, int(bool(hard and due)), now, now))
        loop = self.get(int(cur.lastrowid))
        await self._emit({"loop": loop, "change": "added"})
        return loop  # type: ignore[return-value]

    async def close(self, loop_id: int, status: str = "closed") -> dict[str, Any]:
        if status not in ("closed", "dropped"):
            raise ValueError("status must be closed or dropped")
        now = self._time()
        if self.db.execute("UPDATE open_loops SET status=?, updated_at=?, closed_at=? WHERE id=?",
                           (status, now, now, loop_id)).rowcount == 0:
            raise KeyError(f"no open loop {loop_id}")
        loop = self.get(loop_id)
        await self._emit({"loop": loop, "change": status})
        return loop  # type: ignore[return-value]

    def list(self, status: str = "open") -> list[dict[str, Any]]:
        return self.db.query("SELECT * FROM open_loops WHERE status=? ORDER BY CASE WHEN due='' THEN 1 ELSE 0 END, "
                             "due, created_at", (status,))

    def overdue(self, today: date) -> list[dict[str, Any]]:
        return [loop for loop in self.list() if (d := _date(loop["due"])) is not None and d < today]

    def due_soon(self, today: date, days: int = 2) -> list[dict[str, Any]]:
        return [loop for loop in self.list()
                if (d := _date(loop["due"])) is not None and 0 <= (d - today).days <= days]

    def hard_soon(self, today: date, days: int = 3) -> list[dict[str, Any]]:
        """Hard-dated loops (a filing, a flight) due today through ``days`` out, nearest first. Soft goal dates
        never appear here, and an overdue one is already in ``overdue``."""
        return [loop for loop in self.due_soon(today, days) if loop.get("hard")]

    def stale(self, now: float, days: int = 7) -> list[dict[str, Any]]:
        """Loops nobody has touched in a week: worth a push-or-drop question."""
        return [loop for loop in self.list() if now - loop["updated_at"] > days * 86400 and not loop["due"]]
