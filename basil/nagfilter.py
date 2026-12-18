"""Nag tripwire: the last check before Basil says something unasked.

The user's rule: smarter, not naggy. The prompts already tell the model not to give generic reminders, but a model
can slip, so anything Basil speaks or pushes on his own (the briefing, heads-up, alerts, the weekly review) goes
through here first. Sentences that match the stock-nagging check are dropped and logged; the rest is kept as
written. The user's own words (a reminder he set, a note he sent himself) are never filtered.
"""
from __future__ import annotations

import logging
import re
import time
from collections import deque
from typing import Any

log = logging.getLogger(__name__)

# Kept in step with tests/test_not_naggy.py, which checks the two match.
NAGGING = re.compile(r"\b(pack and|charge (everything|your)|don'?t forget|remember to|make sure (you|to)|bring your|"
                     r"grab your|drink (some )?water|stay hydrated|extra time on the roads?|leave early|safe travels|"
                     r"drive safe|you'?ve got this)\b", re.IGNORECASE)

# Notification kinds that carry the user's own words, not the model's.
OWNERS_WORDS = frozenset({"reminder", "note"})

_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'“(])")
recent: deque[dict[str, Any]] = deque(maxlen=50)  # what was dropped lately, for a look in Systems or a test


def split_sentences(text: str) -> list[str]:
    return [s for s in _SENTENCE.split(text.strip()) if s.strip()]


# Relevance floor (research item 10: default to silence). An unasked line scores 0-1 on what it names that the user can't
# easily see themselves: a number or time, a day, a named place or person, a state change. Under FLOOR it is dropped.
FLOOR = 0.3
_NUMBER = re.compile(r"\d")
_DAYS = re.compile(r"\b(mon|tues?|wed(nes)?|thu(rs)?|fri|sat(ur)?|sun)(day)?\b|\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\b",
                   re.IGNORECASE)
_WHEN = re.compile(r"\b(today|tonight|tomorrow|yesterday|this (morning|afternoon|evening|week)|next week|noon|midnight|"
                   r"minutes?|hours?|days?)\b", re.IGNORECASE)
_CHANGE = re.compile(r"\b(delayed|cancel+ed|moved|rescheduled|overdue|due|expires?|expired|closed|closing|late|freez\w+|"
                     r"below|above|failed|arrived|arrives|landed|conflict\w*|double[- ]booked|new|changed|dropped|rose|"
                     r"snow\w*|storm|warning)\b", re.IGNORECASE)
_NAMED = re.compile(r"(?<![.!?:]\s)(?<!^)\b[A-Z][a-z]{2,}\b")  # a capitalised word that doesn't open a sentence
recent_low: deque[dict[str, Any]] = deque(maxlen=50)  # lines dropped under the floor, next to `recent`


def relevance(text: str) -> float:
    """0-1: how much a line names that the user can't easily see themselves. Pure, so tests pin it."""
    if not text or not text.strip():
        return 0.0
    score = 0.0
    if _NUMBER.search(text):
        score += 0.4
    if _DAYS.search(text):
        score += 0.3
    if _WHEN.search(text):
        score += 0.2
    if _CHANGE.search(text):
        score += 0.3
    if _NAMED.search(text.strip()):
        score += 0.3
    return min(1.0, score)


def below_floor(text: str, where: str = "") -> bool:
    """True (and logged) when an unasked line names nothing specific enough to be worth saying."""
    if not text or not text.strip() or relevance(text) >= FLOOR:
        return False
    log.warning("relevance floor (%s) dropped: %s", where or "unasked", text.strip())
    recent_low.append({"ts": time.time(), "where": where, "text": text.strip(), "score": relevance(text)})
    return True


def strip_nags(text: str, where: str = "") -> str:
    """Return ``text`` without the sentences that nag. Logs each one dropped."""
    if not text or not NAGGING.search(text):
        return text
    keep: list[str] = []
    for sentence in split_sentences(text):
        if NAGGING.search(sentence):
            log.warning("nag tripwire (%s) dropped: %s", where or "unasked", sentence)
            recent.append({"ts": time.time(), "where": where, "sentence": sentence})
        else:
            keep.append(sentence)
    return " ".join(keep).strip()
