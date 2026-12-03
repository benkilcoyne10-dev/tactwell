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
