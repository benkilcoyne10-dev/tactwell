"""A reminder time has to come from the user (Dec 8 model test, case "remind me to call the clerk").

A small local model fills in set_reminder's ``when`` even when nobody said one, and a reminder then rings at a time
nobody chose. ``refuse`` checks ``when`` against the user's own words and answers with what to do instead.

Units and parts of the day ("in 20 minutes", "tonight", "noon") count as a time. A bare number only counts when
``when`` uses the same one, so "buy 2 eggs" isn't a time and "at 5" can't become 6. A day alone means 9 AM, as
``parse_when`` reads it; any other hour on that day is made up.

shortcut: it reads words, not meaning, so "remind me after lunch" lets the model choose the hour; parse the user's
own words with parse_when if made-up hours still get through.
"""
from __future__ import annotations

import re
from typing import Any

from ..timewords import normalize_times
from ..tools.reminders import NUMBER_WORDS, WEEKDAYS

ASK = "The user didn't say when."
ASK_TEXT = f"{ASK} Nothing was set. Ask them what time they want the reminder. Don't pick a time yourself."
DAY_TEXT = (f"{ASK} They named a day but no time, and nothing was set. Send 'when' as just the day they said "
            "(that means 9 AM), or ask them what time.")

_GREETING = re.compile(r"\bgood (?:morning|afternoon|evening|night)\b")
_TIME = re.compile(
    r"\b(?:(?:half|quarter)\b|(?:hours?|minutes?|mins?|hrs?|seconds|secs)\b|noon\b|midday\b|midnight\b|mornings?\b|"
    r"afternoons?\b|evenings?\b|tonight\b|nights?\b|bedtime\b|breakfast\b|lunch(?:time)?\b|dinner(?:time)?\b|"
    r"o'?clock\b|before\b|after\b|same time\b|usual time\b|right now\b)|\bthen[.?!]*$")
_DAY = re.compile(
    r"\b(?:today|tomorrow|tmrw|" + "|".join(d + "s?" for d in WEEKDAYS) + r"|mon|tues?|wed|thurs?|fri|weekdays?|"
    r"weekends?|weeks?|days?|daily|weekly|month|months|christmas|new year'?s|january|february|april|june|july|august|"
    r"september|october|november|december|(?:march|may) \d+|\d+/\d+|\d+(?:st|nd|rd|th))\b")
_WORD_NUMBER = re.compile(r"\b(?:" + "|".join(sorted(NUMBER_WORDS, key=len, reverse=True)) + r")\b")
_DATE = re.compile(r"\b\d+(?:st|nd|rd|th)\b|\b\d+/\d+\b|\b\d+ (?:day|week|month)s?\b|"
                   r"\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.? \d{1,2}\b")
_ISO_DAY = re.compile(r"\b\d{4}-\d{2}-\d{2}[t ]?")
_ISO_END = re.compile(r"(:\d{2}):\d{2}(?:\.\d+)?|(?:z|[+-]\d{2}:?\d{2})$")


def _tidy(text: str) -> str:
    text = normalize_times(str(text or "")).lower().replace("\u2019", "'")
    return _WORD_NUMBER.sub(lambda m: str(NUMBER_WORDS[m.group(0)]), _GREETING.sub(" ", text))


def _numbers(text: str) -> set[int]:
    """The numbers in ``text`` that could be a time: 1145 is 11 and 45, 17 is also 5; zeros don't count."""
    out: set[int] = set()
    for digits in re.findall(r"\d+", text):
        parts = (int(digits[:-2]), int(digits[-2:])) if len(digits) in (3, 4) else (int(digits),)
        for n in parts:
            out |= {n, n - 12} if 12 < n < 24 else {n}
    return out - {0}


def _clock(text: str) -> set[int]:
    """The numbers in ``text`` that could be a time of day, without its dates ("2026-12-09T17:00:00" is 17 and 5)."""
    if _ISO_DAY.search(text):
        text = _ISO_END.sub(r"\1", _ISO_END.sub(r"\1", _ISO_DAY.sub("", text)))
    return _numbers(_DATE.sub(" ", text))


def earlier(messages: list[dict[str, Any]], last: int = 4) -> str:
    """The words of the last few messages before the user's newest one, without <context> blocks or tool results: a
    time from there counts too ("at 5?" "yes")."""
    said: list[tuple[str, str]] = []
    for m in messages:
        content = m.get("content")
        blocks = [{"type": "text", "text": content}] if isinstance(content, str) else content or []
        text = " ".join(str(b.get("text") or "") for b in blocks if isinstance(b, dict) and b.get("type") == "text"
                        and not str(b.get("text") or "").startswith("<context>"))
        if m.get("role") in ("user", "assistant") and text.strip():
            said.append((m["role"], text))
    newest = max((i for i, (role, _) in enumerate(said) if role == "user"), default=0)
    return " ".join(text for _, text in said[max(0, newest - last):newest])


def refuse(when: Any, user_text: str, before: str = "") -> str:
    """Why this ``when`` can't be used, as the tool's answer to the model, or "" when the user did say it."""
    asked, said, past = _tidy(when), _tidy(user_text), _tidy(before)
    clock = _clock(asked)
    if _TIME.search(said) or clock & _clock(said):
        return ""
    words = {m.group(0) for rx in (_TIME, _DAY) for m in rx.finditer(asked)}
    if clock & _clock(past) or any(re.search(rf"\b{re.escape(w)}\b", past) for w in words if _TIME.search(w)):
        return ""
    if _DAY.search(said) or any(re.search(rf"\b{re.escape(w)}\b", past) for w in words):
        made_up = _TIME.search(asked) and not re.search(r"\bmornings?\b", asked)
        return DAY_TEXT if made_up or clock - {9} else ""
    return ASK_TEXT
