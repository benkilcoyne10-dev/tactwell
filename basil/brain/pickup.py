"""Pick up where we left off: a restart no longer wipes the conversation.

The live history lives in this process only, and Basil is restarted many times a day (every upgrade). The user's "yes,
save it" kept landing on a fresh process that had never seen the plan it was about (Dec 14: twice in one day, and a
third ask got no answer at all). The first turn a person takes in a conversation after a start now begins with that
conversation's last few turns, read back from the history Basil already keeps (the episodes table).

Nothing new is stored except the moment a chat was cleared or forgotten, so a cleared chat never comes back.
"""
from __future__ import annotations

import json
import logging
import time
from typing import Any

from . import taint

log = logging.getLogger(__name__)

WINDOW_H = 3    # older than this is a new conversation: memory and recall cover it
TURNS = 6       # exchanges brought back
CLIP = 6000     # characters per message (a plan reply runs 2,000 to 3,000)
CUT_OFF = "(restarted before answering this)"
HEAD = ("(Earlier in this conversation, read back because you were restarted since. It's one thread to the user: carry "
        "it on, resolve 'that'/'it' from here, and don't mention the restart or recap this unless asked.)")
CLEARED = "pickup.cleared"  # settings key: nothing said before this moment is brought back (":<session>" for one chat)


def _db_now(memory: Any) -> tuple[Any, float]:
    """The history's database and its own clock (the one the turns were stamped with)."""
    return getattr(memory, "db", None), float(getattr(memory, "_time", time.time)())


def mark_cleared(memory: Any, session: str | None = None) -> None:
    """A chat was cleared (``session``) or something was forgotten (every chat): don't bring it back after a restart."""
    db, now = _db_now(memory)
    if db is None:
        return
    try:
        db.set_setting(f"{CLEARED}:{session}" if session else CLEARED, repr(now))
    except Exception:  # noqa: BLE001 - never worth failing a clear over
        log.warning("couldn't note that a conversation was cleared", exc_info=True)


def _since(db: Any, session: str, now: float) -> float:
    marks = [now - WINDOW_H * 3600]
    for key in (CLEARED, f"{CLEARED}:{session}"):
        try:
            marks.append(float(db.get_setting(key) or 0))
        except (TypeError, ValueError):
            pass
    return max(marks)


def _held(meta: Any) -> str:
    """The calls that reply was holding for the user's yes (brain/heldline.py), so a yes after the restart can redo them."""
    try:
        held = json.loads(meta or "{}").get("held") or []
    except (ValueError, AttributeError):
        return ""
    calls = [f"{c.get('name')} {json.dumps(c['input'], default=str) if 'input' in c else '(input not kept)'}"
             for c in held if isinstance(c, dict)]
    return "".join(f"\n[held, waiting on the user's yes: {c}]" for c in calls)


def restore(memory: Any, session: str) -> list[dict[str, Any]]:
    """This conversation's last turns as the opening of a new history: one message holding the transcript, then
    Basil's nod. The same shape a summarised conversation starts from (engine._compact), and Basil's own earlier
    replies ride fenced as they do when carried from another surface (cos/thread.py): one may repeat a mail."""
    db, now = _db_now(memory)
    if db is None:
        return []
    try:
        rows = db.query(
            "SELECT role, content, meta FROM episodes WHERE session=? AND ts>? AND role IN ('user','assistant') "
            "ORDER BY id DESC LIMIT ?", (session, _since(db, session, now), TURNS * 2))
    except Exception:  # noqa: BLE001 - a turn never fails because the old ones couldn't be read
        log.warning("couldn't read back the conversation", exc_info=True)
        return []
    lines: list[str] = []
    last = ""
    for row in reversed(rows):
        role, text = row["role"], str(row["content"] or "").strip()[:CLIP]
        if not text or (not lines and role == "assistant"):
            continue
        if role == "user" and last == "user":
            lines.append(f"you: {CUT_OFF}")  # an ask the restart swallowed
        if role == "assistant":
            text += _held(row.get("meta"))
        lines.append(f"user: {text}" if role == "user" else "you: " + taint.fence("your earlier reply", text))
        last = role
    if not lines:
        return []
    if last == "user":
        lines.append(f"you: {CUT_OFF}")
    return [
        {"role": "user", "content": [{"type": "text", "text": HEAD + "\n" + "\n".join(lines)}]},
        {"role": "assistant", "content": [{"type": "text", "text": "Got it. Carrying on from there."}]},
    ]
