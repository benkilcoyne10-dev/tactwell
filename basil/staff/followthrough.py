"""Follow-through (BACKLOG §23): every staff report ends in concrete next actions, each one tap from a task.

Staff are told to close their report with a line starting "Next:" listing up to three actions separated by
semicolons ("Next: call the clerk about the signature range; book the library room for Dec 12"). This module
reads that line back out in plain code. A report written before the rule (or one that forgot) falls back to its
sentences that read as an action for the user ("You could…", "Worth calling…", "Decide whether…", an imperative
first word), so older reports get actions too. Nothing is invented: an action is always the report's own words.

Turning an action into a task is the user's tap (the HUD, or his words to Basil): ``to_task`` adds it to the task
board with the report it came from in the note. A calendar hold is built here (``hold_args``) but made through
Basil's own ``create_calendar_event`` tool, so it keeps that tool's write rules and confirmation step: The user
still approves the hold before anything lands on his calendar.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Any

MAX_ACTIONS = 3
NEXT_LINE = re.compile(r"(?:^|\n|\.\s+)\s*next(?: steps?| actions?)?\s*:\s*(.+?)\s*$", re.I | re.S)
CUE = re.compile(r"^(?:you could|you might|you may want to|worth (?:\w+ing)|decide (?:whether|if|on)|consider|"
                 r"(?:call|email|text|book|reply|ask|check|confirm|schedule|visit|pick|order|sign up|follow up|"
                 r"compare|bring|print|file|send|set up|register|reach out)\b)", re.I)
RULE = ('- Close with one last line starting "Next:" with up to three concrete actions for the user, separated by '
        'semicolons ("Next: call the clerk about the signature range; book the library room for Dec 12"). Leave '
        'it out if there is truly nothing to do.')


def _tidy(text: str) -> str:
    t = " ".join(str(text or "").split()).strip(" .;")
    return (t[:1].upper() + t[1:])[:160] if t else ""


def next_actions(report: str) -> list[str]:
    """The report's next actions: its "Next:" line, else its action-shaped sentences (up to three)."""
    text = str(report or "").strip()
    if not text:
        return []
    m = NEXT_LINE.search(text)
    if m:
        parts = [_tidy(p) for p in re.split(r"\s*;\s*|\s+\d\)\s+", m.group(1))]
        return [p for p in parts if p][:MAX_ACTIONS]
    sentences = re.split(r"(?<=[.!?])\s+", " ".join(text.split()))
    return [_tidy(s) for s in sentences[1:] if CUE.match(s.strip())][:MAX_ACTIONS]  # the first is the answer


async def to_task(board: Any, work: dict[str, Any], index: int) -> dict[str, Any]:
    """The user's tap: action ``index`` of a staff report becomes a task, noting where it came from."""
    actions = next_actions(work.get("report", ""))
    if not 0 <= index < len(actions):
        raise ValueError(f"that report has {len(actions)} next action{'s' if len(actions) != 1 else ''}")
    who = str(work.get("employee") or "staff").title()
    return await board.add(actions[index], note=f"From {who}'s report: {str(work.get('task', ''))[:120]}")


HOLD_MINUTES = (15, 240)  # a hold is at least 15 minutes and at most four hours


def hold_args(work: dict[str, Any], index: int, start: str, minutes: int = 30) -> dict[str, Any]:
    """The ``create_calendar_event`` arguments for holding time for action ``index`` (ISO local start)."""
    actions = next_actions(work.get("report", ""))
    if not 0 <= index < len(actions):
        raise ValueError(f"that report has {len(actions)} next action{'s' if len(actions) != 1 else ''}")
    raw = str(start or "").strip()
    if "T" not in raw and " " not in raw:
        raise ValueError("the hold needs a time of day, like 2026-12-01T15:00")
    try:
        begin = datetime.fromisoformat(raw)
    except ValueError:
        raise ValueError("the hold needs a start time like 2026-12-01T15:00") from None
    span = max(HOLD_MINUTES[0], min(HOLD_MINUTES[1], int(minutes or 30)))
    who = str(work.get("employee") or "staff").title()
    fmt = "%Y-%m-%dT%H:%M:%S"
    begin = begin.replace(tzinfo=None, second=0, microsecond=0)
    return {"title": actions[index], "start": begin.strftime(fmt),
            "end": (begin + timedelta(minutes=span)).strftime(fmt),
            "description": f"Held from {who}'s report: {str(work.get('task', ''))[:160]}"}


async def to_hold(registry: Any, work: dict[str, Any], index: int, start: str, minutes: int, ctx: Any) -> Any:
    """The user's ask: hold time for an action through the calendar tool (its own rules and confirmation apply)."""
    args = hold_args(work, index, start, minutes)
    if registry.get("create_calendar_event") is None:
        return {"status": "unavailable", "reason": "Basil can't write to the calendar right now", "would_hold": args}
    result = await registry.execute("create_calendar_event", args, ctx)
    if result.is_error:
        return {"error": str(result.content)[:300]}
    return {"hold": args, "calendar": result.data}


def register_follow_through_tools(registry: Any, staff: Any, board: Any) -> None:
    from ..security import PERSON_SOURCES
    from ..skills.registry import Tool, obj_schema

    async def staff_follow_through(a: dict[str, Any], c: Any) -> Any:
        work = staff.work(int(a.get("work_id") or 0))
        if work is None:
            return {"error": "no staff report with that id"}
        if a.get("index") is None:
            return {"work_id": work["id"], "employee": work["employee"], "next_actions": next_actions(work["report"])}
        if getattr(c, "source", "") not in PERSON_SOURCES:
            return {"error": "only the user turns a staff action into a task or a calendar hold"}
        try:
            if a.get("hold_start"):
                return await to_hold(registry, work, int(a["index"]), a["hold_start"], int(a.get("minutes") or 30), c)
            return {"task": await to_task(board, work, int(a["index"]))}
        except ValueError as exc:
            return {"error": str(exc)}

    registry.register(Tool(
        "staff_follow_through", "A staff report's next actions (from its 'Next:' line or its action sentences). With "
                                "index (0-based), turn that action into a task on the user's board, only when the user asks. "
                                "Add hold_start (ISO local time) and optional minutes (default 30) to hold calendar "
                                "time for it instead; that goes through the calendar's own confirmation.",
        obj_schema({"work_id": {"type": "integer"}, "index": {"type": "integer"},
                    "hold_start": {"type": "string"}, "minutes": {"type": "integer"}}, ["work_id"]),
        staff_follow_through, category="cos", timeout_s=20))
