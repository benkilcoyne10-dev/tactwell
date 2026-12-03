"""Clean slate protocol (BACKLOG §23): "Basil, clean slate" turns a pile-up into one fresh list of three.

Two steps, so nothing moves without the user seeing it first:

1. ``plan``: what it would do. Every open task whose due date has passed gets a new date, spread one a day over
   the next working days (most overdue first, never more than one a day, weekends skipped) instead of all landing
   tomorrow; the tasks with no update in three weeks and no date are listed as quiet; and the three things to do
   first are picked: anything waiting on the user's one answer, then the soonest dated, then the newest.
2. ``apply`` (the user's yes only): the new dates are written, the quiet tasks are parked (a task state that keeps
   them out of every list until the user asks for them), and the old values are kept so "undo clean slate" puts every
   date back and every parked task back on the list exactly.

Nothing is deleted or marked done. Plain code, no model call.
"""
from __future__ import annotations

import json
import time
from datetime import date, datetime, timedelta
from typing import Any

UNDO_KEY = "cleanslate.undo"
QUIET_DAYS = 21
NOTE_AGE_S = 86400  # unread notifications older than this are the backlog a clean slate clears


def _due(task: dict[str, Any]) -> date | None:
    try:
        return datetime.fromisoformat(str(task.get("due") or "")).date() if task.get("due") else None
    except ValueError:
        return None


def next_workdays(today: date, n: int) -> list[date]:
    out, d = [], today
    while len(out) < n:
        d += timedelta(days=1)
        if d.weekday() < 5:
            out.append(d)
    return out


def plan(tasks: list[dict[str, Any]], today: date, now_ts: float) -> dict[str, Any]:
    open_ = [t for t in tasks if t.get("state") != "done"]
    overdue = sorted((t for t in open_ if (_due(t) or today) < today), key=lambda t: (_due(t), t["id"]))
    days = next_workdays(today, len(overdue))
    moves = [{"id": t["id"], "title": t["title"], "from": t["due"], "to": d.isoformat()}
             for t, d in zip(overdue, days)]
    quiet = [{"id": t["id"], "title": t["title"]} for t in open_
             if not t.get("due") and t.get("state") == "working"
             and now_ts - float(t.get("updated_at") or now_ts) >= QUIET_DAYS * 86400]
    moved = {m["id"]: m["to"] for m in moves}

    def rank(t: dict[str, Any]) -> tuple[Any, ...]:
        due = moved.get(t["id"]) or str(t.get("due") or "")
        return (t.get("state") != "waiting_on_you", due == "", due, -float(t.get("updated_at") or 0))

    quiet_ids = {q["id"] for q in quiet}
    three = [{"id": t["id"], "title": t["title"], "due": moved.get(t["id"]) or t.get("due") or ""}
             for t in sorted((t for t in open_ if t["id"] not in quiet_ids), key=rank)[:3]]
    if moves or quiet:
        n_days = len({m["to"] for m in moves})
        line = (f"Clean slate: {len(moves)} task{'s past their date get' if len(moves) != 1 else ' past its date gets'} new dates over the "
                f"next {n_days} working day{'s' if n_days != 1 else ''}" if moves else "Clean slate: nothing past its date")
        line += (f"; {len(quiet)} quiet for 3+ weeks parked (out of your list, nothing deleted)" if quiet else "") + "."
    else:
        line = "Already clean: nothing past its date and nothing gone quiet."
    if three:
        line += " First three: " + "; ".join(t["title"] for t in three) + "."
    return {"moves": moves, "quiet": quiet, "three": three, "line": line}


class CleanSlate:
    def __init__(self, db: Any, board: Any, clock: Any, notifier: Any = None) -> None:
        self.db = db
        self.board = board
        self.clock = clock
        self.notifier = notifier

    def old_notes(self) -> list[int]:
        """Unread notifications older than a day: the backlog a clean slate clears (marked seen, never deleted).
        Anything held for quiet hours stays, since it hasn't reached the user yet."""
        if self.notifier is None:
            return []
        cutoff = self.clock.now().timestamp() - NOTE_AGE_S
        try:
            rows = self.notifier.list(limit=500, unseen_only=True)
        except Exception:  # noqa: BLE001
            return []
        return [int(r["id"]) for r in rows if float(r.get("ts") or 0) < cutoff and not r.get("held_for_quiet")]

    def plan(self) -> dict[str, Any]:
        now = self.clock.now()
        p = plan(self.board.list(), now.date(), now.timestamp())
        notes = self.old_notes()
        if notes:
            p["old_notifications"] = len(notes)
            n = f"{len(notes)} unread notification{'s' if len(notes) != 1 else ''} older than a day marked read"
            p["line"] = (p["line"].replace("Already clean: nothing past its date and nothing gone quiet.",
                                           f"Clean slate: nothing past its date; {n}.") if p["line"].startswith("Already")
                         else p["line"].replace(".", f"; {n}.", 1))
        return p

    async def apply(self) -> dict[str, Any]:
        p = self.plan()
        for m in p["moves"]:
            await self.board.update(m["id"], due=m["to"])
        parked = []
        for q in p["quiet"]:
            task = self.board.get(int(q["id"]))
            if task is not None and task.get("state") == "working":
                await self.board.update(int(q["id"]), state="parked")
                parked.append(int(q["id"]))
        notes = self.old_notes()
        if notes:
            self.notifier.mark_seen(notes)
        if p["moves"] or notes or parked:
            self.db.set_setting(UNDO_KEY, json.dumps({"at": time.time(), "moves": p["moves"], "notes": notes,
                                                      "parked": parked}))
        return {**p, "parked": parked, "applied": True}

    async def undo(self) -> dict[str, Any]:
        try:
            saved = json.loads(self.db.get_setting(UNDO_KEY, "{}") or "{}")
        except json.JSONDecodeError:
            saved = {}
        moves = saved.get("moves") or []
        notes = [int(i) for i in saved.get("notes") or []]
        parked = [int(i) for i in saved.get("parked") or []]
        put_back = 0
        for m in moves:
            task = self.board.get(int(m["id"]))
            if task is not None and task.get("due") == m["to"]:  # only if nothing changed it since
                await self.board.update(int(m["id"]), due=m["from"])
                put_back += 1
        unparked = 0
        for pid in parked:
            task = self.board.get(pid)
            if task is not None and task.get("state") == "parked":  # only if the user hasn't moved it since
                await self.board.update(pid, state="working")
                unparked += 1
        if notes:  # unread again, exactly the ones the slate cleared
            marks = ",".join("?" * len(notes))
            self.db.execute(f"UPDATE notifications SET seen=0 WHERE id IN ({marks})", notes)
        self.db.set_setting(UNDO_KEY, "{}")
        if not moves and not notes and not parked:
            return {"put_back": 0, "line": "No clean slate to undo."}
        parts = [f"{put_back} date{'s' if put_back != 1 else ''}"]
        if unparked:
            parts.append(f"{unparked} parked task{'s' if unparked != 1 else ''} back on your list")
        if notes:
            parts.append(f"{len(notes)} unread notification{'s' if len(notes) != 1 else ''}")
        line = "Put back " + (", ".join(parts[:-1]) + " and " + parts[-1] if len(parts) > 1 else parts[0]) + "."
        return {"put_back": put_back, "unparked": unparked, "unread_again": len(notes), "line": line}


def register_clean_slate_tools(registry: Any, slate: CleanSlate) -> None:
    from ..security import PERSON_SOURCES
    from ..skills.registry import Tool, obj_schema

    async def clean_slate(a: dict[str, Any], c: Any) -> Any:
        action = str(a.get("action") or "plan")
        if action in ("apply", "undo") and getattr(c, "source", "") not in PERSON_SOURCES:
            return {"error": "only the user applies or undoes a clean slate", **slate.plan()}
        if action == "apply":
            return await slate.apply()
        if action == "undo":
            return await slate.undo()
        return {**slate.plan(), "note": "Nothing has changed yet: say yes to apply. Nothing is deleted."}

    registry.register(Tool(
        "clean_slate", "\"Basil, clean slate\": plan (default) shows new dates for tasks past their date (spread one a "
                       "working day), the tasks quiet for 3+ weeks, and the three to do first. apply only after the user "
                       "says yes to the plan; undo puts every date back.",
        obj_schema({"action": {"type": "string", "enum": ["plan", "apply", "undo"]}}),
        clean_slate, category="cos", timeout_s=15))
