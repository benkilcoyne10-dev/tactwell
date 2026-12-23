"""Repeat guard: Basil never says the same unasked thing a third time when nothing moved.

Dec 11: "Fresh start 14 of 33 done, next: ..." rode every welcome-home line for days, and old DMV and ride
questions kept coming back weeks after the user had their license and car. In their words: a broken record. So every line
Basil says on his own (notices, the welcome-home readout, the briefing's items) asks here first:

* **repeat**: the same line was already said unasked twice in the last 7 days, its state hasn't changed and the user
  hasn't said a word about it since. Numbers are left out of the comparison ("3 days past its date" is the same
  line as "4 days past its date"), but a count like "14 of 33" is the line's state, so real progress lets it
  through again. A caller can pass its own ``key`` and ``state`` instead.
* **past**: the line's own date is more than a day gone ("your appointment on Dec 2", a step due Nov 30).

The user's own words (reminders, alarms, timers they set) and safety alerts never come here (``EXEMPT``).
"""
from __future__ import annotations

import json
import logging
import re
import time
from collections import deque
from datetime import date, datetime, timedelta
from typing import Any, Callable

log = logging.getLogger(__name__)

SETTING = "repeats.said"
WINDOW_S = 7 * 86400
LIMIT = 2  # said this many times unchanged already: the next one is dropped
STALE_DAYS = 1  # a line whose own date is more than this many days gone is not raised unasked
MAX_KEYS = 400
# The user's own words, safety, and notices that record something that just happened (a session, a mail hit)
EXEMPT = frozenset({"reminder", "note", "alarm", "timer", "security", "anomaly", "safety", "smoke", "door", "leak",
                    "flight", "flight_change", "gym", "workout", "watch", "deal", "focus", "speaker", "mic", "station",
                    "selfcheck", "watchdog", "power", "network", "simulator", "screens"})

_RATIO = re.compile(r"\b(\d+)\s*(?:of|/)\s*(\d+)\b")
_TOKEN = re.compile(r"[a-z]+|\d+")
_WORD = re.compile(r"[a-z]{4,}")
_FILLER = {"that", "this", "with", "your", "from", "have", "just", "about", "next", "will", "what", "when", "then",
           "there", "they", "them", "were", "been", "into", "still", "start", "today", "tomorrow", "days"}
_MONTHS = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov",
                                       "dec"), start=1)}
# a date the line is *about*: "due Dec 2", "on Nov 30", "appointment on 12/3", "by 2026-11-28"
_DATE = re.compile(r"\b(?:due|on|by|for|until|appointment|meeting|deadline)\s+(?:the\s+)?"
                   r"(?:(?:mon|tues|wednes|thurs|fri|satur|sun)day,?\s+)?"
                   r"(?:(jan|feb|mar|apr|may|jun|jul|aug|sept?|oct|nov|dec)[a-z]*\.?\s+(\d{1,2})(?!\d|:)"
                   r"|(\d{4})-(\d{2})-(\d{2})|(\d{1,2})/(\d{1,2})(?![/\d]))", re.I)
recent: deque[dict[str, Any]] = deque(maxlen=50)  # what was held back lately, for a look in Systems or a test


def norm(text: str) -> str:
    """The line with its numbers blanked: what makes two sayings 'the same thing'."""
    return " ".join("#" if t.isdigit() else t for t in _TOKEN.findall((text or "").lower()))


def state_of(text: str) -> str:
    """The counts in a line ("14 of 33"): when they change, the line is news again."""
    return ";".join(f"{a}/{b}" for a, b in _RATIO.findall(text or ""))


def _words(text: str) -> set[str]:
    return {w for w in _WORD.findall((text or "").lower()) if w not in _FILLER}


def _near(month: int, day: int, today: date) -> date | None:
    """A month and day without a year, read as the one nearest today."""
    try:
        d = date(today.year, month, day)
        if (d - today).days > 182:
            d = d.replace(year=d.year - 1)
        elif (today - d).days > 182:
            d = d.replace(year=d.year + 1)
    except ValueError:  # no such day, or February 29 with no leap year beside this one
        return None
    return d


def past_date(text: str, today: date) -> date | None:
    """The line's own date if every date it is about is more than ``STALE_DAYS`` gone, else None."""
    found: list[date] = []
    for m in _DATE.finditer(text or ""):
        d: date | None = None
        if m.group(1):
            d = _near(_MONTHS[m.group(1).lower()[:3]], int(m.group(2)), today)
        elif m.group(3):
            try:
                d = date(int(m.group(3)), int(m.group(4)), int(m.group(5)))
            except ValueError:
                d = None
        elif m.group(6):
            d = _near(int(m.group(6)), int(m.group(7)), today)
        if d is not None:
            found.append(d)
    if not found or max(found) >= today - timedelta(days=STALE_DAYS):
        return None
    return max(found)


class RepeatGuard:
    def __init__(self, db: Any, now_fn: Callable[[], datetime] | None = None) -> None:
        self.db = db
        self._now = now_fn or (lambda: datetime.now().astimezone())

    def _load(self) -> dict[str, list[list[Any]]]:
        try:
            data = json.loads(self.db.get_setting(SETTING, "{}") or "{}")
        except (TypeError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def _save(self, data: dict[str, list[list[Any]]]) -> None:
        if len(data) > MAX_KEYS:  # the keys said longest ago go first
            data = dict(sorted(data.items(), key=lambda kv: max((e[0] for e in kv[1]), default=0))[-MAX_KEYS:])
        self.db.set_setting(SETTING, json.dumps(data))

    def _last_reply(self, since: float, text: str) -> float:
        """When the user last said something about this line after ``since`` (their words share its words), else 0."""
        mine = _words(text)
        if not mine:
            return 0.0
        need = min(2, len(mine))
        try:
            rows = self.db.query("SELECT ts, content FROM episodes WHERE role='user' AND ts>? ORDER BY id DESC "
                                 "LIMIT 200", (since,))
        except Exception:  # noqa: BLE001 - no conversation log yet
            return 0.0
        return max((float(r["ts"]) for r in rows if len(mine & _words(str(r["content"]))) >= need), default=0.0)

    def check(self, text: str, key: str = "", state: str | None = None, when: date | None = None) -> str:
        """Why this line should not go out ("repeat" or "past"), or "" when it may. Records nothing."""
        now = self._now()
        today = now.date()
        if when is not None and when < today - timedelta(days=STALE_DAYS):
            return "past"
        if when is None and past_date(text, today) is not None:
            return "past"
        k, st, ts = key or norm(text), state_of(text) if state is None else state, now.timestamp()
        if not k:
            return ""
        same = [float(e[0]) for e in self._load().get(k, []) if ts - float(e[0]) < WINDOW_S and e[1] == st]
        if len(same) < LIMIT:
            return ""
        replied = self._last_reply(min(same), text)  # a word from the user about it starts the count again
        return "repeat" if sum(1 for t in same if t > replied) >= LIMIT else ""

    def said(self, text: str, key: str = "", state: str | None = None) -> None:
        k = key or norm(text)
        if not k:
            return
        ts = self._now().timestamp()
        data = self._load()
        kept = [e for e in data.get(k, []) if ts - float(e[0]) < WINDOW_S]
        data[k] = (kept + [[ts, state_of(text) if state is None else state]])[-10:]
        self._save(data)

    def allow(self, text: str, key: str = "", state: str | None = None, when: date | None = None,
              where: str = "") -> bool:
        """True (and recorded as said) when the line may go out; False (and logged) when it is held back."""
        why = self.check(text, key, state, when)
        if why:
            log.info("repeat guard (%s) held back a %s line: %s", where or "unasked", why, text[:160])
            recent.append({"ts": time.time(), "where": where, "why": why, "text": text})
            return False
        self.said(text, key, state)
        return True
