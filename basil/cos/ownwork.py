"""Handled for you: what got done in the last day without being asked, for the phone's home screen.

Read from records that already exist (the "done on my own" log, the task board, the inbox sorter): nothing here acts,
and nothing is worded as done unless a record says so. An entry carries ``undo_id`` only while its undo still works.
"""
from __future__ import annotations

import time
from datetime import datetime
from typing import Any, Callable

from ..undo import WINDOW_S

DAY_S = 24 * 3600
SHOWN = 4


def can_undo(db: Any, undo_id: Any, now: float) -> bool:
    """Undo is offered only while it still works: not used yet and inside its window."""
    return undo_id is not None and db.one(
        "SELECT 1 AS x FROM undo_journal WHERE id=? AND status='pending' AND ts>?", (undo_id, now - WINDOW_S)) is not None


def own_work(db: Any, done: list[dict[str, Any]], time_fn: Callable[[], float] = time.time) -> dict[str, Any]:
    """``done``: the ladder's log, newest first. The shape is {"items": [], "more": n, "own": [{text, undo_id?}]}."""
    now = time_fn()
    own: list[dict[str, Any]] = []
    for d in done:
        try:
            at = datetime.fromisoformat(str(d.get("at"))).timestamp()
        except ValueError:
            continue
        if at < now - DAY_S or not d.get("text"):
            continue
        row: dict[str, Any] = {"text": str(d["text"])}
        if can_undo(db, d.get("undo_id"), now):
            row["undo_id"] = d["undo_id"]
        own.append(row)
    for r in db.query("SELECT title FROM tasks WHERE state='done' AND done_at>? ORDER BY done_at DESC LIMIT 20", (now - DAY_S,)):
        own.append({"text": f"Finished: {r['title']}"})
    mail = db.one("SELECT COUNT(*) AS n, SUM(status='open') AS yours FROM inbox_items "
                  "WHERE status!='new' AND summary!='(not triaged)' AND created_at>?", (now - DAY_S,))
    if mail and mail["n"]:
        yours = int(mail["yours"] or 0)
        own.append({"text": f"Read {mail['n']} new email{'s' if mail['n'] != 1 else ''}: "
                            + (f"{yours} need{'s' if yours == 1 else ''} you" if yours else "nothing needs you")})
    return {"items": [], "more": max(0, len(own) - SHOWN), "own": own[:SHOWN]}
