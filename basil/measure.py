"""How well requests go, counted per day on this PC only. Off until the user switches it on (Basil → Settings).

One table (``request_stats``): a row per local date, category and outcome holding counts, never one per request,
and no words, audio, person, device or room. Seven days are kept. What I keep exports and clears it. The words of
the last request per session stay in memory for 20 s, to spot a correction, and are never written.
"""
from __future__ import annotations

import json
import logging
import re
import time
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import timedelta
from difflib import SequenceMatcher
from typing import Any

log = logging.getLogger(__name__)

SETTING = "switch.request_stats"  # the Switchboard's override row
KEEP_DAYS = 7
CORRECT_S = 20.0
# closed: the table's CHECKs in db.py list the same words
CATEGORIES = ("chat", "house", "reminders", "tasks", "mail_calendar", "media", "phone", "pc", "health", "memory",
              "info", "briefing", "files", "system")
OUTCOMES = ("success", "failure", "unknown")
LATENCY = ((1, "lat_under_1s"), (3, "lat_1_to_3s"), (8, "lat_3_to_8s"), (20, "lat_8_to_20s"),
           (float("inf"), "lat_over_20s"))
TOOL_CATEGORY = {  # the registry's Tool.category; one that isn't here is dropped
    "house": "house", "home_assistant": "house", "reminders": "reminders", "tasks": "tasks", "cos": "tasks",
    "google": "mail_calendar", "media": "media", "phone": "phone", "pc": "pc", "health": "health", "gym": "health",
    "memory": "memory", "mindmap": "memory", "info": "info", "briefing": "briefing", "files": "files",
    "system": "system", "skills": "system", "skill": "system", "claude": "system"}
INSTANT_CATEGORY = {  # cos/instant.py answer names, by their first word
    "time": "info", "date": "info", "timer": "reminders", "reminder": "reminders", "task": "tasks",
    "waiting": "tasks", "doors": "house", "lights": "house", "plug": "house", "thermostat": "house",
    "spotify": "media", "surround": "media", "bluetooth": "system", "netwatch": "system", "driving": "system"}
# these answers raise when they can't do it; the house ones note success themselves once the device took it
INSTANT_SURE = {"time", "date", "timer", "timer_left", "timer_cancel", "reminder", "task"}
_CANCEL = re.compile(r"^(?:(?:hey|ok|okay) )?(?:basil )?(?:(?:no )?(?:(?:cancel|undo)(?: (?:that|it|this))?(?: please)?$"
                     r"|never ?mind\b|scratch that\b|i meant\b|i said\b|that'?s not what i\b))")


@dataclass
class Turn:
    session: str
    text: str  # in memory only
    started: float
    audible: bool  # a spoken turn waits for sound; a typed one for words on screen
    clock: Any
    category: str = ""
    outcome: str = "unknown"
    first: float | None = None
    done: bool = False
    corrected: str = ""
    row: tuple[str, str, str] | None = None


TURN: ContextVar[Turn | None] = ContextVar("basil_measure_turn", default=None)
HEARD_AT: ContextVar[float | None] = ContextVar("basil_measure_heard_at", default=None)  # end of speech


def note(category: str = "", outcome: str = "") -> None:
    """What the code that handled this request knows about it."""
    turn = TURN.get()
    if turn is None or turn.done:
        return
    turn.category = category or turn.category
    turn.outcome = outcome or turn.outcome


def note_instant(name: str) -> None:
    note(INSTANT_CATEGORY.get(name.split("_")[0], ""), "success" if name in INSTANT_SURE else "")


def note_brain(reply: Any, registry: Any) -> None:
    """From the tools that ran. No tool: "chat", and nobody knows whether the words were right."""
    if TURN.get() is None:  # counting is off: nothing here may touch the reply
        return
    calls = getattr(reply, "tool_calls", None) or []
    stop = getattr(reply, "stop_reason", "")
    category = "" if calls else "chat"
    for call in calls:
        category = TOOL_CATEGORY.get(getattr(registry.get(call["name"]), "category", ""), "")
        if category:
            break
    outcome = "unknown"
    if stop in ("refusal", "tool_limit", "interrupted") or (calls and not any(c["ok"] for c in calls)):
        outcome = "failure"
    elif calls and stop in ("end_turn", "local") and all(c["ok"] for c in calls) and not any(
            re.search(r'"error"|"status": "(?:pending|refused|not_confirmed|failed|unsure|started)', str(c["result"]))
            for c in calls):
        outcome = "success"
    note(category, outcome)


def mark(audible: bool) -> None:
    """The first sound (``audible``) or words on screen of this request's answer."""
    turn = TURN.get()
    if turn is not None and not turn.done and turn.first is None and turn.audible == audible:
        turn.first = turn.clock()


def _words(text: str) -> str:
    t = " ".join(re.sub(r"[^a-z0-9' ]+", " ", text.lower()).split())
    return re.sub(r"^(?:(?:hey|ok|okay) )?basil ", "", t)


def correction(previous: str, text: str) -> str:
    """"cancel" for a cancel/undo/"no, I meant" phrase, "repeat" for the same request said again, else ""."""
    before, now = _words(previous), _words(text)
    if _CANCEL.match(now):
        return "cancel"
    # shortcut: letters in common, so "kitchen lights on" then "bedroom lights on" can count; compare meaning if so
    return "repeat" if before and now and SequenceMatcher(None, before, now).ratio() >= 0.75 else ""


class Measure:
    def __init__(self, db: Any, today: Any, clock: Any = time.monotonic) -> None:
        self.db, self.today, self.clock = db, today, clock
        self._last: dict[str, Turn] = {}

    @property
    def on(self) -> bool:
        return self.db.get_setting(SETTING, "") == json.dumps("on")

    def forget(self) -> None:
        self._last.clear()

    def heard(self, session: str, text: str, audible: bool = False) -> Turn | None:
        """A request just arrived. Counts it as a correction of the one before when it is one."""
        TURN.set(None)
        if not self.on or session.startswith("zz-test"):
            self.forget()
            return None
        now = self.clock()
        turn = Turn(session, text, HEARD_AT.get() or now, audible, self.clock)
        self._last = {s: t for s, t in self._last.items() if now - t.started <= CORRECT_S}
        previous = self._last.get(session)
        if previous is not None and (kind := correction(previous.text, text)):
            if previous.row is not None:
                self._count(previous.row, [f"corrected_{kind}"])
            elif not previous.done:  # still being answered: counted when it is
                previous.corrected = kind
        self._last[session] = turn
        TURN.set(turn)
        return turn

    def finish(self, turn: Turn | None, answered: bool = True) -> None:
        if turn is None or turn.done:
            return
        turn.done = True
        try:
            self._write(turn, answered)
        except Exception:  # noqa: BLE001 - counting never costs the user their answer
            log.debug("request not counted", exc_info=True)

    def _write(self, turn: Turn, answered: bool) -> None:
        if not self.on or turn.category not in CATEGORIES:
            return
        if answered and turn.first is None and not turn.audible:
            turn.first = self.clock()
        outcome = turn.outcome if turn.outcome in OUTCOMES else "unknown"
        turn.row = (self.today().isoformat(), turn.category, outcome)
        add = ["requests"]
        if turn.first is not None:
            add.append(next(column for limit, column in LATENCY if turn.first - turn.started < limit))
        if turn.corrected:
            add.append(f"corrected_{turn.corrected}")
        self.db.execute("INSERT OR IGNORE INTO request_stats(day, category, outcome) VALUES(?, ?, ?)", turn.row)
        self._count(turn.row, add)
        self.prune()

    def _count(self, row: tuple[str, str, str], columns: list[str]) -> None:
        sets = ", ".join(f"{c}={c}+1" for c in columns)  # column names from this file only
        self.db.execute(f"UPDATE request_stats SET {sets} WHERE day=? AND category=? AND outcome=?", row)

    def prune(self) -> None:
        oldest = (self.today() - timedelta(days=KEEP_DAYS - 1)).isoformat()
        self.db.execute("DELETE FROM request_stats WHERE day<?", (oldest,))
