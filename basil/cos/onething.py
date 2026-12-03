"""The one thing: across every mission, the single most important action right now, with a 25-minute focus start.

Picked in code from the missions board, which already orders missions by need (at risk, then behind, then the
soonest deadline) and gives each its next best move with the reason from the user's numbers. Asked by voice ("what's
the one thing?") it answers instantly; "start the one thing" (or the Today card's Start) opens a 25-minute focus
block named for the move, which holds everything non-urgent until it ends. Only the user starts a block.
"""
from __future__ import annotations

import logging
import re
from typing import Any

log = logging.getLogger(__name__)

FOCUS_MIN = 25
_ASK = re.compile(r"\b(?:what'?s|whats|what is|give me|tell me)\s+(?:the|my)\s+one thing\b|^(?:the )?one thing\??$"
                  r"|\bmost important thing (?:right now|today|to do)\b|\bwhat matters most (?:right now|today)\b")
_START = re.compile(r"^(?:ok(?:ay)?,? )?(?:start|begin|do|let'?s do)\s+(?:the|my)\s+one thing(?: now)?$")


def _norm(text: str) -> str:
    t = re.sub(r"\s+", " ", (text or "").strip().lower())
    return re.sub(r"^(?:hey |ok |okay )?basil[, ]+", "", t).rstrip("?.! ")


class OneThing:
    def __init__(self, missions: Any, focus: Any = None) -> None:
        self.missions, self.focus = missions, focus

    def pick(self) -> dict[str, Any] | None:
        if self.missions is None:
            return None
        try:
            rows = self.missions.board()["missions"]
        except Exception:  # noqa: BLE001
            log.debug("one thing: missions failed", exc_info=True)
            return None
        for r in rows:
            move = r.get("next_move") or {}
            if r.get("status") != "done" and move.get("move"):
                return {"mission": r.get("name", ""), "mission_id": r.get("id", ""), "move": move["move"],
                        "why": move.get("why") or r.get("line") or "", "status": r.get("status_label") or r.get("status"),
                        "minutes": FOCUS_MIN}
        return None

    def card(self) -> dict[str, Any]:
        one = self.pick()
        focus = None
        if self.focus is not None:
            try:
                st = self.focus.status()
                focus = st if st.get("active") else None
            except Exception:  # noqa: BLE001
                focus = None
        return {"one": one, "focus": focus}

    async def start(self, person: bool = True) -> dict[str, Any]:
        if not person:
            raise PermissionError("only the user starts a focus block")
        one = self.pick()
        if one is None:
            raise LookupError("no mission has a next move right now")
        if self.focus is None:
            raise LookupError("focus mode isn't available")
        block = await self.focus.start(FOCUS_MIN, label=one["move"][:80])
        return {"one": one, "focus": block}

    async def answer(self, text: str, person: bool = False) -> str | None:
        t = _norm(text)
        if _START.match(t):
            if not person:
                return None
            try:
                out = await self.start(person=True)
            except LookupError as exc:
                return f"I can't start it: {exc}."
            return f"Focus: {out['one']['move'].rstrip('.')}, for {FOCUS_MIN} minutes. Everything else waits."
        if not _ASK.search(t):
            return None
        one = self.pick()
        if one is None:
            return "No mission has a next move right now, so there's no one thing to name."
        why = f" Why: {one['why'].rstrip('.')}." if one.get("why") else ""
        return (f"The one thing: {one['move'].rstrip('.')}, for {one['mission']}.{why} "
                f"Say \"start the one thing\" for a {FOCUS_MIN}-minute focus block.")
