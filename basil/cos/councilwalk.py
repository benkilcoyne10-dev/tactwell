"""War council by voice (BACKLOG §23, vision 2026-11-28): the weekly review run out loud, one bet at a time.

"Basil, war council" (from the user himself: voice, HUD chat or a station) opens with every mission's numbers in one
breath, then the council's bets one at a time. The user answers each with "yes", "change it" (then says the new move)
or "skip"; "stop" ends it. A yes makes the bet one of this week's bets, which "plan my week" places first; the
calendar hold it gets still waits for the user's yes at the Google write gate. Nothing here writes the calendar.

The council itself (review, bets, the one model call a week) is basil/cos/warcouncil.py, reused as is.
"""
from __future__ import annotations

import logging
import re
import time
from datetime import date
from typing import Any

log = logging.getLogger(__name__)

IDLE_S = 300.0
_START = re.compile(r"^(?:let'?s (?:do|hold|run) )?(?:the |a |my )?war council(?: by voice| with me| out loud)?$"
                    r"|^(?:hold|run|start) (?:the |a |my )?war council(?: by voice| with me| out loud)?$"
                    r"|^walk me through (?:the |my )?war council$")
_CMDS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("stop", re.compile(r"^(?:stop|done|i'?m done|that'?s (?:it|enough|all)|end|quit|enough|cancel|finish)$")),
    ("repeat", re.compile(r"^(?:repeat|say (?:that|it) again|again|what was that)$")),
    ("change", re.compile(r"^(?:change(?: it| that)?|change the bet|different (?:bet|move)|swap it|something else)$")),
    ("yes", re.compile(r"^(?:yes|yeah|yep|yup|do it|go ahead|ok(?:ay)?|sure|accept(?: it)?|deal|i'?m in|take it)$")),
    ("skip", re.compile(r"^(?:skip(?: it)?|no|nope|pass|not this week|drop it|next)$")),
)
_BARE = {"yes", "yeah", "yep", "ok", "okay", "sure", "go ahead", "do it", "no", "nope"}


def _norm(text: str) -> str:
    t = re.sub(r"^\s*(hey |ok |okay )?basil[, ]+", "", str(text or "").strip().lower())
    t = re.sub(r"[^\w' ]+", " ", t)
    t = re.sub(r"\b(please|thanks|thank you)\b", "", t)
    return " ".join(t.split())


def is_start(text: str) -> bool:
    return bool(_START.match(_norm(text)))


def command(text: str) -> str | None:
    t = _norm(text)
    for name, pat in _CMDS:
        if pat.match(t):
            return name
    return None


def numbers_line(review: list[dict[str, Any]]) -> str:
    """Every open mission in one breath: its status line, plus how far it moved this week when it did."""
    bits = []
    for r in review:
        if r.get("status") == "done":
            continue
        line = str(r.get("line") or r.get("name") or "").rstrip(".")
        if r.get("moved"):
            line += f", {'+' if r['moved'] > 0 else '−'}{abs(r['moved']):g} this week"
        bits.append(line)
    return ". ".join(bits) + "." if bits else "No open missions to review."


class CouncilWalk:
    def __init__(self, council: Any, time_fn: Any = time.monotonic, busy_fn: Any = None) -> None:
        self.council, self._time, self.busy_fn = council, time_fn, busy_fn
        self.active = False
        self.index = 0
        self.changing = False
        self.tally = {"yes": 0, "changed": 0, "skipped": 0}
        self._last = 0.0
        self._c: dict[str, Any] | None = None

    # ------------------------------------------------------------------ the bets
    def _bets(self) -> list[dict[str, Any]]:
        return list((self._c or {}).get("bets") or [])

    def _present(self, lead: str = "") -> str:
        bets = self._bets()
        while self.index < len(bets) and bets[self.index].get("state") in ("accepted", "skipped"):
            self.index += 1  # already answered (a council resumed later the same week)
        if self.index >= len(bets):
            return self._finish(lead)
        b = bets[self.index]
        n = len(bets)
        which = "Last bet" if self.index == n - 1 else ("First bet" if self.index == 0 else f"Bet {self.index + 1}")
        why = str(b.get("why") or "").strip().rstrip(".")
        return (f"{lead}{which}, {b.get('name')}: {str(b.get('move') or '').rstrip('.')}."
                f"{' ' + why + '.' if why else ''} Yes, change it, or skip?")

    def _finish(self, lead: str) -> str:
        t = self.tally
        self.active, self.changing = False, False
        took = t["yes"] + t["changed"]
        if not took and not t["skipped"]:
            return (lead + "No bets to decide this week.").strip()
        bits = [f"{took} bet{'s' if took != 1 else ''} for this week" if took else "no bets taken",
                f"{t['skipped']} skipped" if t["skipped"] else ""]
        tail = (" Say \"plan my week\" and I'll place them first; any calendar hold still waits for your yes."
                if took else "")
        return (lead + "That's the council: " + ", ".join(b for b in bits if b) + "." + tail).strip()

    def _set(self, state: str, move: str | None = None) -> dict[str, Any]:
        c = self._c or {}
        mission = c["bets"][self.index].get("mission")
        # re-read first: what the user answered on screen during the walk must survive this save
        sunday = c.get("sunday")
        fresh = self.council.cached(date.fromisoformat(sunday) if sunday else None) or c
        at = next((i for i, b in enumerate(fresh.get("bets") or []) if b.get("mission") == mission), None)
        if at is not None:
            c = self._c = fresh
            self.index = at
        bet = c["bets"][self.index]
        bet["state"] = state
        if move:
            bet["move"], bet["by"] = move, "owner"
        if state == "skipped":  # its proposed block goes with it
            for blk in c.get("blocks") or []:
                if blk.get("mission") == bet.get("mission") and blk.get("state") == "proposed":
                    blk["state"] = "declined"
        self.council._save(c)
        return bet

    # ------------------------------------------------------------------ turns
    async def start(self) -> str:
        self._c = await self.council.hold()
        self.active, self.index, self.changing = True, 0, False
        self.owner: tuple[str, str | None] | None = None
        self.tally = {"yes": 0, "changed": 0, "skipped": 0}
        self._last = self._time()
        lead = numbers_line(self._c.get("review") or []) + " "
        if not self._bets():
            self.active = False
            return lead + "No bets this week: every mission is done or has no next move."
        return self._present(lead)

    async def answer(self, text: str, source: str) -> str | None:
        from .hold import PERSON, conversation

        if source not in PERSON:
            return None  # only the user runs the council by voice; background turns get the plain spoken summary
        if is_start(text):
            said = await self.start()
            self.owner = conversation(source)
            return said
        if not self.active:
            return None
        if self._time() - self._last > IDLE_S:
            self.active, self.changing = False, False
            return None
        if self.owner and conversation(source) != self.owner:
            return None  # only the conversation that started the walk answers it
        self.owner = conversation(source)
        if self.changing:
            cmd = command(text)
            if cmd == "stop":
                return self._finish("Stopped. ")
            if cmd in ("skip", "repeat", "yes", "change"):
                self.changing = False
                if cmd == "skip":
                    self._set("skipped")
                    self.tally["skipped"] += 1
                    self.index += 1
                    return self._present("Skipped. ")
                return self._present()
            move = " ".join(str(text).strip().split()).rstrip(".")[:160]
            move = re.sub(r"^\s*(hey |ok |okay )?basil[, ]+", "", move, flags=re.I)
            if len(move) < 3:
                return "What should the bet be instead?"
            self.changing = False
            self._last = self._time()
            self._set("accepted", move[:1].upper() + move[1:])
            self.tally["changed"] += 1
            self.index += 1
            return self._present("Changed and taken. ")
        cmd = command(text)
        if cmd is None:
            return None  # something else: the rest of Basil answers; the council stays open
        said = _norm(text)
        if (said in _BARE or said.startswith(("cancel", "never"))) and self.busy_fn is not None and self.busy_fn():
            return None  # a yes, no or cancel while a confirmation is pending belongs to that confirmation
        self._last = self._time()
        if cmd == "stop":
            return self._finish("Stopped. ")
        if cmd == "repeat":
            return self._present()
        if cmd == "change":
            self.changing = True
            return "What should the bet be instead?"
        if cmd == "skip":
            self._set("skipped")
            self.tally["skipped"] += 1
            self.index += 1
            return self._present("Skipped. ")
        self._set("accepted")
        self.tally["yes"] += 1
        self.index += 1
        return self._present("Taken. ")

    def snapshot(self) -> dict[str, Any]:
        return {"active": self.active, "index": self.index, "changing": self.changing, "tally": dict(self.tally)}


def accepted_bets(council: Any) -> list[dict[str, Any]]:
    """This week's bets the user said yes to (or changed), for the week planner to place first."""
    try:
        c = council.cached()
    except Exception:  # noqa: BLE001
        return []
    return [b for b in (c or {}).get("bets") or [] if b.get("state") == "accepted"]
