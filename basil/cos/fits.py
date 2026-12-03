"""What fits: "Basil, I've got 20 minutes" picks the one thing that fits.

Across the Fresh Start plan (with the user's own estimates), coursework (sized from its steps or its kind of work),
the loops he owes people and the questions Basil is waiting on him for: due soonest among what fits whole, the
smaller on a tie. A big thing due today or tomorrow outranks a small one due later, as a start on its first step.
One line, and "start" (or Start on Today) begins a focus block of exactly that length with the pick as its label.
"""
from __future__ import annotations

import logging
import re
from datetime import date, datetime, timedelta
from typing import Any

log = logging.getLogger(__name__)
FOLLOW_UP_S = 300  # "start" counts for five minutes after the suggestion
_WORDS = {"a": 1.0, "an": 1.0, "one": 1.0, "two": 2.0, "three": 3.0, "four": 4.0, "five": 5.0, "ten": 10.0,
          "fifteen": 15.0, "twenty": 20.0, "thirty": 30.0, "forty": 40.0, "forty five": 45.0, "fifty": 50.0,
          "ninety": 90.0, "half an": 0.5, "half a": 0.5, "a half": 0.5}
_NUM = (r"(?P<n>\d{1,3}(?:\.\d)?|half an?|a half|an?|one|two|three|four|five|ten|fifteen|twenty|thirty"
        r"|forty[- ]five|forty|fifty|ninety)")
_UNIT = r"(?:free |spare |more )?(?P<unit>minutes?|mins?|hours?|hrs?)(?P<half> and a half)?"
_HAVE = re.compile(rf"^(?:so )?(?:i(?:'ve| have)? got|i have|i got|got)\s+(?:about |like |maybe |only |just |roughly )?"
                   rf"{_NUM}\s+{_UNIT}(?:\s+(?:free|spare|to kill|to spare|left|now|before\b.*|until\b.*|till\b.*))?$")
_WHAT = re.compile(rf"^what (?:fits|can i (?:do|get done|knock out|finish)|should i (?:do|work on|tackle)|could i do)"
                   rf" (?:in|with) (?:about |the next |a )?{_NUM}\s+{_UNIT}(?:\s+.*)?$")
_START = re.compile(r"^(?:(?:ok(?:ay)?|yes|yeah|sure|alright),? )?(?:start(?: it| that| the (?:block|timer|clock))?"
                    r"|let'?s go|let'?s do it|let'?s start)$")


def _norm(text: str) -> str:
    t = re.sub(r"^\s*(hey |ok |okay )?basil[, ]+", "", text.strip().lower().replace("’", "'"))
    return re.sub(r"\s+", " ", t).rstrip("?.! ")


def parse(text: str) -> int | None:
    """Minutes the user says he has, from "I've got 20 minutes" / "what fits in an hour?"; None if not that."""
    m = _HAVE.match(_norm(text)) or _WHAT.match(_norm(text))
    if not m:
        return None
    raw = m.group("n").replace("-", " ")
    n = float(raw) if raw[0].isdigit() else _WORDS.get(raw)
    if n is None:
        return None
    hours = m.group("unit").startswith("h")
    minutes = n * 60 if hours else n
    if m.group("half") and hours:
        minutes += 30
    minutes = int(round(minutes))
    return minutes if 5 <= minutes <= 240 else None


def _day(value: Any) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10]) if value else None
    except ValueError:
        return None


def span(minutes: int) -> str:
    if minutes == 60:
        return "an hour"
    if minutes >= 120 and minutes % 60 == 0:
        return f"{minutes // 60} hours"
    return f"{minutes} minutes"


def _mins(minutes: int) -> str:
    if minutes < 60:
        return f"{minutes} min"
    h, m = divmod(minutes, 60)
    return f"{h} h {m:02d} m" if m else f"{h} h"


def _due_words(due: date | None, today: date) -> str:
    if due is None:
        return ""
    days = (due - today).days
    if days < 0:
        return "overdue"
    if days == 0:
        return "due today"
    if days == 1:
        return "due tomorrow"
    return f"due {due:%a}" if days < 7 else f"due {due:%b} {due.day}"


_DANGLING = {"a", "an", "and", "at", "before", "by", "for", "in", "of", "on", "or", "the", "to", "whether", "with",
             "about", "after", "from", "into", "your", "my", "+", "&", "-"}


def short(title: str, limit: int = 60) -> str:
    """A focus label that ends on a whole thought: cut at a word, never on "before" or "the"."""
    if len(title) <= limit:
        return title
    words = title[:limit + 1].split(" ")[:-1] if title[limit:limit + 1] != " " else title[:limit].split(" ")
    while words and words[-1].lower().strip(",:;") in _DANGLING:
        words.pop()
    return " ".join(words).rstrip(" ,:;") or title[:limit]


def pick(options: list[dict[str, Any]], budget: int, today: date) -> dict[str, Any] | None:
    """The one option for ``budget`` minutes: whole fits by due date (smaller on a tie), unless something too big
    to finish is due by tomorrow and nothing that fits is as pressing; then a start on that."""
    far = date.max

    def due(o: dict[str, Any]) -> date:
        return o["due"] or far

    whole = [o for o in options if 0 < o["minutes"] <= budget]
    starts = [o for o in options if o.get("startable") and budget >= 15 and (o["minutes"] == 0 or o["minutes"] > budget)]
    w = min(whole, key=lambda o: (due(o), o["minutes"]), default=None)
    s = min(starts, key=lambda o: (due(o), 0 if o.get("first") else 1), default=None)
    # a real block of time goes to the bigger thing due sooner; a short one only when that thing is due by tomorrow
    window = today + timedelta(days=7 if budget >= 45 else 1)
    if s is not None and s["due"] is not None and s["due"] <= window and (w is None or due(w) > s["due"]):
        return {**s, "mode": "start"}
    if w is not None:
        return {**w, "mode": "whole"}
    if s is not None:
        return {**s, "mode": "start"}
    return None


class WhatFits:
    def __init__(self, clock: Any, fresh: Any = None, coursework: Any = None, loops: Any = None, board: Any = None,
                 focus: Any = None) -> None:
        self.clock = clock
        self.fresh = fresh
        self.coursework = coursework
        self.loops = loops
        self.board = board
        self.focus = focus
        self._offer: tuple[datetime, dict[str, Any]] | None = None

    async def options(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        if self.fresh is not None and getattr(self.fresh, "available", False):
            for i in self.fresh.open_items():
                out.append({"kind": "plan", "title": i["title"], "minutes": int(i.get("minutes") or 0),
                            "due": _day(i.get("due")), "first": str(i.get("first_action") or ""), "startable": True})
        if self.coursework is not None and getattr(self.coursework, "enabled", False) and \
                not getattr(self.coursework, "quiet", False):
            try:
                plan = await self.coursework.plan(14)
            except Exception:  # noqa: BLE001 - a feed hiccup just leaves coursework out
                log.debug("coursework plan failed", exc_info=True)
                plan = {"items": []}
            for a in plan.get("items") or []:
                if a.get("done"):
                    continue
                steps = a.get("steps") or []
                first = str(steps[0].get("text") or "") if steps and isinstance(steps[0], dict) else ""
                title = f"{a['course']} {a['title']}" if a.get("course") else str(a["title"])
                out.append({"kind": "course", "title": title, "minutes": int(a.get("minutes") or 0),
                            "due": _day(a.get("due")), "first": first, "startable": True})
        if self.loops is not None:
            for loop in self.loops.list("open"):
                if (loop.get("direction") or "i_owe") != "i_owe":
                    continue
                who = str(loop.get("who") or "")
                what = str(loop["what"])
                title = what if not who or who.lower() in what.lower() else f"{what} ({who})"
                out.append({"kind": "loop", "title": title, "minutes": 10, "due": _day(loop.get("due")), "first": "",
                            "startable": False})
        if self.board is not None:
            for t in self.board.list(state="waiting_on_you"):
                question = str(t.get("question") or t.get("title") or "")
                out.append({"kind": "answer", "title": f"Answer Basil: {question}", "minutes": 5,
                            "due": _day(t.get("due")), "first": "", "startable": False})
        return out

    async def suggest(self, minutes: int) -> dict[str, Any]:
        today = self.clock.now().date()
        chosen = pick(await self.options(), minutes, today)
        if chosen is None:
            return {"minutes": minutes, "pick": None, "line": f"Nothing open fits in {span(minutes)}.", "say": ""}
        due = _due_words(chosen["due"], today)
        if chosen["mode"] == "whole":
            extra = ", ".join(x for x in (f"about {_mins(chosen['minutes'])}", due) if x)
            line = f"In {span(minutes)}: {chosen['title']} ({extra})."
            left = minutes - chosen["minutes"]
            if left >= 10:  # the rest of a longer block: the next thing that fits whole in what's left
                rest = [o for o in await self.options() if o["title"] != chosen["title"]]
                then = pick(rest, left, today)
                if then is not None and then["mode"] == "whole":
                    after = ", ".join(x for x in (f"about {_mins(then['minutes'])}", _due_words(then["due"], today)) if x)
                    line += f" Then {then['title'][:1].lower() + then['title'][1:]} ({after})."
        else:
            size = f"about {_mins(chosen['minutes'])} in all" if chosen["minutes"] else ""
            extra = ", ".join(x for x in (size, due) if x)
            first = f" First: {chosen['first'].rstrip('.')}." if chosen["first"] else ""
            line = f"In {span(minutes)}: make a start on {chosen['title']}{f' ({extra})' if extra else ''}.{first}"
        label = short(chosen["title"])
        public = {k: (v.isoformat() if isinstance(v, date) else v) for k, v in chosen.items()}
        return {"minutes": minutes, "pick": public, "label": label, "line": line,
                "say": f"Say \"start\" and I'll hold everything else for {span(minutes)}."}

    async def start(self, minutes: int, label: str) -> str:
        if self.focus is None:
            return "Focus mode isn't available right now."
        await self.focus.start(minutes, label)
        return f"Focus on {label} for {span(minutes)}. I'll hold everything that isn't urgent."

    async def answer(self, text: str, person: bool = True) -> str | None:
        now = self.clock.now()
        if _START.match(_norm(text)):
            if self._offer is None or not person:
                return None
            at, offer = self._offer
            if (now - at).total_seconds() > FOLLOW_UP_S:
                self._offer = None
                return None
            self._offer = None
            return await self.start(offer["minutes"], offer["label"])
        budget = parse(text)
        if budget is None:
            return None
        out = await self.suggest(budget)
        self._offer = (now, {"minutes": budget, "label": out["label"]}) if out["pick"] and person else None
        return f"{out['line']} {out['say']}".strip()
