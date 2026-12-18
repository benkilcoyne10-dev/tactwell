"""A coach who believes in them: a push to be better, never a nag. Offered at the "close" setting only.

A push is only ever about a goal the user set themselves, built from their own records and nothing else:

* a strength target they set (the lift log's pace against the date);
* a habit they track (a run of days reaching a mark);
* a weekly count they told Basil ("four lifts a week"), against the lift log;
* something they said they'd do that has a date (an open loop they owe).

Each one is the facts plus one next step (the first open stretch on their calendar when there is one). When they're
winning it names the win and offers the next notch up. One push per goal per day. A "no", or a push that got no
answer by the next day, counts against that goal; two in a week and it's dropped until Monday. A push they answered
is never said again. Nothing from 9 PM to 8 AM. No goal is ever made up, and there's no generic reminder here.
"""
from __future__ import annotations

import json
import re
from datetime import date, datetime, time as clock_time, timedelta
from typing import Any

STATE_KEY, LAST_KEY = "closeness.pushes", "closeness.push_last"
QUIET_FROM, QUIET_TO = 21, 8  # their bedtime to their morning: no pushes
MAX_A_DAY = 2  # across every goal, so a good week of goals never turns into a stream
DROP_AFTER = 2  # "no" or no answer this many times in a week: that goal rests until Monday
MARKS = (7, 14, 21, 30, 50, 75, 100, 150, 200, 365)
SLOT_MIN = 45
_NUMBERS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7}
_WEEKLY = re.compile(r"\b(\d|one|two|three|four|five|six|seven) (?:lifts?|lifting sessions?|workouts?|"
                     r"gym sessions?|training sessions?) (?:a|per|this|each|every) week\b", re.I)
_NO = re.compile(r"^(?:no+|nope|nah|not (?:today|now|tonight|this week)|skip(?: it| that)?|drop it|leave it|"
                 r"stop(?: pushing)?|pass)\b", re.I)
_YES = re.compile(r"^(?:yes|yeah|yep|ok(?:ay)?|sure|will do|on it|done|did it|do it|book it|deal|fine)\b", re.I)
_WORD = re.compile(r"[a-z]{4,}")
PUSH_HOW = ("Say it once, as a coach who believes in them: the facts, then the one next step. No guilt and no "
            "\"should\". If they say no, that's the end of it.")
RAISE_HOW = "Name the win plainly, then offer the next notch once. It's their call."


def quiet(now: datetime) -> bool:
    return now.hour >= QUIET_FROM or now.hour < QUIET_TO


def _clock(t: datetime) -> str:
    return t.strftime("%I:%M %p").lstrip("0").replace(":00", "")


class Pushes:
    def __init__(self, db: Any, clock: Any, targets: Any = None, habits: Any = None, loops: Any = None,
                 memory: Any = None, google: Any = None, learner: Any = None) -> None:
        self.db, self.clock, self.targets, self.habits = db, clock, targets, habits
        self.loops, self.memory, self.google = loops, memory, google
        self.learner = learner  # silent learning (memory/silent.py): when they usually train

    def _state(self) -> dict[str, dict[str, Any]]:
        try:
            data = json.loads(self.db.get_setting(STATE_KEY, "") or "{}")
        except json.JSONDecodeError:
            data = {}
        return data if isinstance(data, dict) else {}

    # ------------------------------------------------------------------ the one next step
    async def _open_slot(self) -> str:
        """The first open stretch today or tomorrow, as words; "" when the calendar can't say."""
        if self.google is None or getattr(self.google, "name", "") == "fixture":
            return ""
        from .weekend import free_blocks

        now = self.clock.now()
        try:
            start = datetime.combine(now.date(), clock_time(0), tzinfo=now.tzinfo)
            events = await self.google.events(start, start + timedelta(days=2))
        except Exception:  # noqa: BLE001 - no calendar: the push goes without a slot
            return ""
        for day in (now.date(), now.date() + timedelta(days=1)):
            blocks = free_blocks(day, events, now.tzinfo, (clock_time(QUIET_TO), clock_time(QUIET_FROM)),
                                 not_before=now if day == now.date() else None)
            for s, e in sorted(blocks, key=lambda b: b[0]):
                if (e - s).total_seconds() >= SLOT_MIN * 60:
                    return f"{'Today' if day == now.date() else f'{day:%A}'} {_clock(s)} to {_clock(e)} is open."
        return ""

    # ------------------------------------------------------------------ their goals, from their records
    def _strength(self) -> list[dict[str, Any]]:
        out = []
        for s in (self.targets.board()["targets"] if self.targets is not None else []):
            goal, ex, target, cur = f"lift:{s['exercise']}", s["exercise"].title(), s["target"], s["current"]
            set_line = f"They set {ex} {target:g} by {s['by']}."
            if s["status"] == "done":
                out.append({"goal": goal, "kind": "raise", "next": f"{target + 10:g} is the next plate jump.",
                            "say": f"{ex} is at {cur:g}, past the {target:g} you set; {target + 10:g} is the next "
                                   "plate jump.",
                            "facts": f"{set_line} They're there: their estimated one-rep max is {cur:g}."})
            elif s["status"] == "on_track":
                notch = int(s["projected"] // 5 * 5)
                out.append({"goal": goal, "kind": "raise",
                            "next": f"At this pace {notch} by the same date is in reach." if notch > target else "",
                            "say": f"{ex} is at {cur:g} and on pace for {s['projected']:g} by {s['by']}, against "
                                   f"the {target:g} you set.",
                            "facts": f"{set_line} They're at {cur:g}, gaining {s['per_week']:g} lb a week, on pace "
                                     f"to land at {s['projected']:g}."})
            elif s["per_week"] is not None and s["days_left"] > 0:
                out.append({"goal": goal, "kind": "push", "slot": True, "training": s["days_left"] > 1,
                            "say": f"{ex} is at {cur:g} with {s['days_left']} days to the {target:g} you set; the "
                                   f"date takes {s['need_per_week']:g} lb a week and the trend is {s['per_week']:g}.",
                            "facts": f"{set_line} They're at {cur:g} with {s['days_left']} days left. The trend is "
                                     f"{s['per_week']:g} lb a week and the date needs {s['need_per_week']:g}."})
        return out

    def _habits(self) -> list[dict[str, Any]]:
        out = []
        for h in (self.habits.list() if self.habits is not None else []):
            st = self.habits.stats(h["key"])
            if st["done_today"] and st["streak"] in MARKS:
                nxt = next((m for m in MARKS if m > st["streak"]), None)
                out.append({"goal": f"habit:{h['key']}", "kind": "raise",
                            "say": f"{h['name']} is at {st['streak']} days running"
                                   + (f"; {nxt} is the next mark." if nxt else "."),
                            "facts": f"{h['name']}, a habit they track: {st['streak']} days running as of today.",
                            "next": f"{nxt} is the next mark." if nxt else ""})
        return out

    def _weekly(self, today: date) -> list[dict[str, Any]]:
        if self.memory is None:
            return []
        said = next((m for m in (_WEEKLY.search(r["content"]) for r in self.memory.list(limit=400)
                                 if r.get("provenance") == "stated") if m), None)
        if said is None:
            return []
        want = _NUMBERS.get(said.group(1).lower()) or int(said.group(1))
        monday = today - timedelta(days=today.weekday())
        done = len(self.db.query("SELECT DISTINCT day FROM lift_sets WHERE day>=? AND day<=?",
                                 (monday.isoformat(), today.isoformat())))
        left = 6 - today.weekday()  # days after today
        facts = (f"They said {want} lifts a week. This week they're at {done}, with {left} day{'s' * (left != 1)} left "
                 "after today.")
        if done >= want:
            return [{"goal": "weekly:lifts", "kind": "raise", "facts": facts,
                     "say": f"{done} lifts this week against the {want} you said; {want + 1} next week is the "
                            "next notch.",
                     "next": f"{want + 1} next week is the next notch, if they want it."}]
        if want - done <= left + 1:  # still reachable: otherwise there's nothing useful to say
            return [{"goal": "weekly:lifts", "kind": "push", "facts": facts, "slot": True,
                     "training": want - done <= left,  # no day to spare: it's due today, so it doesn't wait
                     "say": f"You said {want} lifts this week: you're at {done} with {left} day{'s' * (left != 1)} "
                            "left after today."}]
        return []

    def _owed(self, today: date) -> list[dict[str, Any]]:
        out = []
        for loop in (self.loops.due_soon(today, days=1) if self.loops is not None else []):
            if loop.get("direction") != "i_owe":
                continue
            when = "today" if loop["due"] == today.isoformat() else "tomorrow"
            who = f" {loop['who']}" if loop.get("who") else ""
            out.append({"goal": f"owed:{loop['id']}", "kind": "push", "slot": True,
                        "say": f"Due {when}, as you told{who or ' me'}: {loop['what']}.",
                        "facts": f"They told{who or ' you'} they'd do this, and it's due {when}: \"{loop['what']}\"."})
        return out

    async def candidates(self) -> list[dict[str, Any]]:
        """Every push there is to make right now, wins first. A source that can't be read is left out."""
        today, out = self.clock.now().date(), []
        for source in (self._strength, self._habits, lambda: self._weekly(today), lambda: self._owed(today)):
            try:
                out += source()
            except Exception:  # noqa: BLE001 - never a made-up push from a half-read record
                continue
        from .closeness import DROPPED  # a topic they dropped is never pushed

        return sorted((c for c in out if not DROPPED.search(c["facts"])), key=lambda c: c["kind"] != "raise")

    # ------------------------------------------------------------------ one at a time, and backing off
    async def next(self, mark: bool = True) -> dict[str, Any] | None:
        """The one push to make now, marked as made; None in quiet hours and when there's nothing fair to say.
        ``mark=False`` only looks: the morning judgment asks first and marks it once it's one of the three."""
        now = self.clock.now()
        if quiet(now):
            return None
        today, week, state = now.date().isoformat(), "%d-W%02d" % now.isocalendar()[:2], self._state()
        if sum(1 for s in state.values() if s.get("day") == today) >= MAX_A_DAY:
            return None
        picked = None
        for c in await self.candidates():
            if c.get("training") and self.learner is not None and self.learner.training_wait():
                continue  # let them go first: not counted against the goal
            s = state.setdefault(c["goal"], {})
            if s.get("week") != week:
                s.update(week=week, misses=0)
            if s.get("open") and s.get("day") != today:  # said on an earlier day and never answered
                s.update(open=False, misses=s.get("misses", 0) + 1)
            sig = c["facts"]
            if picked or s.get("misses", 0) >= DROP_AFTER or s.get("day") == today or sig in s.get("answered", []):
                continue
            if c.get("slot"):
                c["next"] = await self._open_slot()
            s.update(day=today, sig=sig, open=True)
            picked = c
        if mark:
            self.db.set_setting(STATE_KEY, json.dumps(state))
            self.db.set_setting(LAST_KEY, picked["goal"] if picked else "")
        if picked:
            picked["line"] = self.line(picked)
        return picked

    def heard(self, text: str) -> str:
        """Their next words after a push: "no" counts against that goal, an answer closes it. Returns no | yes | ""."""
        goal = self.db.get_setting(LAST_KEY, "") or ""
        state = self._state()
        s = state.get(goal) or {}
        if not goal or not s.get("open"):
            return ""
        said = text.strip().lower()
        no = bool(_NO.match(said))
        yes = not no and bool(_YES.match(said) or set(_WORD.findall(said)) & set(_WORD.findall(s["sig"].lower())))
        if no or yes:
            s.update(open=False, answered=[*s.get("answered", []), s["sig"]][-20:],
                     misses=s.get("misses", 0) + (1 if no else 0))
            self.db.set_setting(STATE_KEY, json.dumps(state))
        self.db.set_setting(LAST_KEY, "")  # only their very next words count as the answer
        return "no" if no else "yes" if yes else ""

    @staticmethod
    def line(c: dict[str, Any]) -> str:
        nxt = c.get("next") or ""
        if c["kind"] == "raise":
            return f"A win on a goal they set themselves. {c['facts']} {nxt} {RAISE_HOW}".replace("  ", " ")
        step = f"A next step: {nxt}" if nxt else "Offer to find them a time for it."
        return f"A push, on a goal they set themselves. {c['facts']} {step} {PUSH_HOW}"
