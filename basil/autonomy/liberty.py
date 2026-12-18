""" "I've taken the liberty": in a category the user set to do-and-tell, Basil acts and reports in one line with an undo.

    "I turned on the porch light since there was motion at the front door after dark. Undo?"

The ladder decides (``autonomy/ladder.py``):

* ``ask``: nothing happens; the user gets "Want me to …? (why)".
* ``tell``: Basil acts, then says the one line. When the action left a reversible entry in the undo journal the
  line ends in "Undo?", the phone notification gets an Undo button (a one-time token, ``push_actions.py``),
  the HUD toast gets one too, and "Basil, undo that" works by voice.
* ``do``: Basil acts quietly; the line goes to the "done on my own" log only.

An undo only ever reverses: it never unlocks, opens or disarms anything (``undo.py``), and the fixed gates
(unlock, open, disarm, money, send) are never a category here, so they always stay behind the user's yes.
"""
from __future__ import annotations

import logging
from typing import Any, Awaitable, Callable

log = logging.getLogger(__name__)

Act = Callable[[], Awaitable[Any]]


def liberty_line(past: str, because: str, undoable: bool) -> str:
    """ "I moved the training block to 4 PM since the last meeting ran long. Undo?" """
    past = " ".join(str(past).split()).rstrip(".")
    because = " ".join(str(because).split()).rstrip(".")
    line = f"I {past}" + (f" since {because[0].lower() + because[1:]}" if because else "") + "."
    return line + (" Undo?" if undoable else "")


def _undo_id(entry: Any) -> int | None:
    if isinstance(entry, dict) and entry.get("id") is not None and entry.get("kind") not in (None, "blocked"):
        return int(entry["id"])
    return None


class Liberty:
    def __init__(self, ladder: Any, notifier: Any = None) -> None:
        self.ladder = ladder
        self.notifier = notifier

    async def take(self, category: str, *, ask: str, past: str, because: str, act: Act) -> dict[str, Any]:
        """``ask``: "turn on the porch light"; ``past``: "turned on the porch light"; ``act`` does it and returns
        the undo-journal entry it left (or None). Returns what happened and the line the user saw."""
        level = self.ladder.level(category)
        if level == "ask":
            text = f"Want me to {ask.rstrip('.?')}? " + (f"({because.rstrip('.')})" if because else "")
            await self._say("suggestion", text.strip(), None)
            return {"acted": False, "level": level, "text": text.strip()}
        entry = await act()
        undo_id = _undo_id(entry)
        line = liberty_line(past, because, undo_id is not None)
        try:
            self.ladder.record(category, line, undo_id)
        except Exception:  # noqa: BLE001
            log.debug("ladder log failed", exc_info=True)
        if level == "tell":
            await self._say("liberty", line, {"undo_id": undo_id} if undo_id is not None else None)
        return {"acted": True, "level": level, "text": line, "undo_id": undo_id}

    async def _say(self, kind: str, text: str, ref: dict[str, Any] | None) -> None:
        if self.notifier is None:
            return
        try:
            await self.notifier.notify(kind, text, ref=ref)
        except Exception:  # noqa: BLE001 - the log and the journal still have it
            log.exception("saying a liberty line failed")


def register_liberty_tools(registry: Any, liberty: Liberty, journal: Any) -> None:
    """For Basil's own unasked turns: after acting in a do-and-tell category, report it in one line with an Undo."""
    import time

    from ..skills.registry import Tool, obj_schema

    async def took_liberty(a: dict[str, Any], c: Any) -> Any:
        if getattr(c, "source", "") not in ("autonomous", "scheduler"):
            return {"error": "only for things Basil did on his own; with the user, just answer him"}
        category = str(a.get("category") or "")
        if not liberty.ladder.may_act(category):
            return {"error": f"{category or 'that'} is set to ask: propose it instead of doing it"}

        async def act() -> Any:  # the action already ran; attach its undo if it just left one
            entry = journal.last() if journal is not None else None
            mine = entry and entry.get("source") in ("autonomous", "scheduler")  # never undo what the user did
            return entry if mine and time.time() - float(entry.get("ts") or 0) < 180 else None

        return await liberty.take(category, ask=str(a.get("past") or ""), past=str(a.get("past") or ""),
                                  because=str(a.get("because") or ""), act=act)

    registry.register(Tool(
        "took_liberty", "After doing something unasked in a category the user set to do-and-tell (or just-do), report it: "
        "past = what you did ('moved the training block to 4 PM'), because = why, with the data behind it ('the last "
        "meeting ran long'). The user "
        "gets one line ending in 'Undo?' when it can be undone. Refused for categories set to ask.",
        obj_schema({"category": {"type": "string", "enum": ["calendar_holds", "reminders", "drafts", "house_scenes",
                                                             "safe_house_steps", "staff_work"]},
                    "past": {"type": "string"}, "because": {"type": "string"}}, ["category", "past", "because"]),
        took_liberty, category="info", skill_callable=False))
