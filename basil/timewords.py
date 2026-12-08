"""Times as speech to text writes them, tidied before anything reads them (Dec 7, fix list item 4).

Dec 7: "330 pm" came back from Basil as "What's 3:30 for?". Speech to text writes "330 pm", "3.30pm", "3 30 p.m.",
and nothing downstream read those as a time. ``normalize_times`` turns each into "3:30 PM" (and "7pm" into "7 PM",
"at 3.30" into "at 3:30"). Only numbers with an AM/PM after them, or "at" before them, are touched: "it cost 3.30",
"room 1145" and "version 1.2" stay as they are.
"""
from __future__ import annotations

import re

_MERIDIEM = r"(?P<m>[ap])\.?\s?m\b\.?"
# "330 pm", "1145am", "3.30 pm", "3:30 p.m.", "3 30 pm"
_WITH_MINUTES = re.compile(r"\b(?P<h>1[0-2]|0?[1-9])(?:[:.]|\s)?(?P<mm>[0-5]\d)\s*" + _MERIDIEM, re.I)
# "7pm", "7 p.m."
_HOUR_ONLY = re.compile(r"(?<![:\d])\b(?P<h>1[0-2]|0?[1-9])\s*" + _MERIDIEM, re.I)
# "at 3.30" (no AM/PM: the reminder parser picks morning or evening)
_AT_DOT = re.compile(r"\b(?P<at>at|for|by|until|till)\s+(?P<h>[01]?\d|2[0-3])\.(?P<mm>[0-5]\d)\b(?!\.\d)", re.I)
# a bare time, the whole utterance ("3:30 PM", "at 7 PM", "3:30")
BARE_TIME = re.compile(r"^(?:at |for )?(?:1[0-2]|0?[1-9])(?::[0-5]\d)?\s?(?:AM|PM)$|^(?:at |for )?(?:[01]?\d|2[0-3]):[0-5]\d$",
                       re.I)


def normalize_times(text: str) -> str:
    if not text:
        return text
    out = _WITH_MINUTES.sub(lambda m: f"{int(m['h'])}:{m['mm']} {m['m'].upper()}M", text)
    out = _HOUR_ONLY.sub(lambda m: f"{int(m['h'])} {m['m'].upper()}M", out)
    out = _AT_DOT.sub(lambda m: f"{m['at']} {int(m['h'])}:{m['mm']}", out)
    return out


def bare_time(text: str) -> str:
    """The time, when ``text`` is only a time ("330 pm" -> "3:30 PM"), else ""."""
    tidy = normalize_times(" ".join((text or "").split())).strip(" .!?,")
    return re.sub(r"^(?:at|for) ", "", tidy, flags=re.I) if BARE_TIME.match(tidy) else ""
