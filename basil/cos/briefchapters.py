"""Briefing chapters: the morning briefing split into schedule, needs you, health, house and plan.

* ``split(text)`` cuts the briefing (Claude's or the plain one) into contiguous chapters by sentence, each with its
  character offset and its share of the whole, so the HUD player can show chapter chips that seek the episode.
* ``BriefingPlayer`` follows a briefing spoken aloud. The user's voice already stops playback (barge-in); then "next"
  or "skip" speaks the rest from the next chapter, "skip to health" / "go to the house" jumps, and "back" or
  "repeat that" replays the chapter that was playing. Where it was is estimated from the time since it started at
  a steady speaking rate. Plain code, no model call; only a person can drive it; it lapses after ten minutes.
"""
from __future__ import annotations

import re
import time
from typing import Any

CHAPTERS: tuple[tuple[str, str], ...] = (("schedule", "Schedule"), ("needs", "Needs you"), ("health", "Health"),
                                         ("house", "House"), ("plan", "Plan"))
LABELS = {"intro": "Start", **dict(CHAPTERS)}
_KEYWORDS: dict[str, tuple[str, ...]] = {
    "schedule": ("calendar", "meeting", "appointment", "left today", "on today", "today:", "tonight", "this morning",
                 "this afternoon", "flight", "weather", "high of", "low of", "snow", "rain", "roads", "heads up",
                 "event", "call at", "class", "session at"),
    "needs": ("waiting on you", "waiting for your", "needs you", "need you", "email", "mail", "inbox", "overdue", "past its date",
              "open loop", "loop", "reply", "replied", "deadline", "due ", "reminder", "owe", "held overnight",
              "overnight i held", "your yes"),
    "health": ("sleep", "slept", "readiness", "recovery", "hrv", "resting heart", "body battery", "training",
               "workout", "lift", "run ", "steps", "health"),
    "house": ("house", "garage", "door", "lock", "thermostat", "furnace", "porch", "maple", "lights", "degrees inside"),
    "plan": ("next step", "fresh start", "the plan", "start with", "first action", "mission", "campaign",
             "signatures", "nomination", "acme coaching", "focus"),
}
CHARS_PER_S = 14.0  # Basil's speaking rate, near enough for "which chapter was playing"
ACTIVE_S = 600.0

_SENT = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])")


def _sentences(text: str) -> list[tuple[int, str]]:
    out, pos = [], 0
    for part in _SENT.split(text):
        start = text.find(part, pos)
        if part.strip():
            out.append((start, part))
        pos = start + len(part)
    return out


_LEADS = {"next step": "plan", "your next step": "plan", "health": "health", "recovery": "health", "house": "house",
          "at home": "house", "heads up": "schedule", "today": "schedule", "mail worth a look": "needs",
          "overdue": "needs", "computer": "house"}


def classify(sentence: str) -> str | None:
    low = sentence.lower().strip()
    lead = re.match(r"^([a-z' ]{3,24})[:,]", low)  # "Next step: …", "Health: …" says its own chapter
    if lead and lead.group(1).strip() in _LEADS:
        return _LEADS[lead.group(1).strip()]
    best, score = None, 0
    for key, _ in CHAPTERS:
        n = sum(1 for k in _KEYWORDS[key] if k in low)
        if n > score:
            best, score = key, n
    return best


def split(text: str) -> list[dict[str, Any]]:
    """Contiguous chapters in the order spoken: key, label, text, start (char offset) and share (0..1 start)."""
    text = str(text or "").strip()
    if not text:
        return []
    segs: list[dict[str, Any]] = []
    for start, sentence in _sentences(text):
        key = classify(sentence) or (segs[-1]["key"] if segs else "intro")
        if segs and segs[-1]["key"] == key:
            continue  # same chapter: it runs on to the next boundary
        segs.append({"key": key, "label": LABELS[key], "start": start})
    for i, s in enumerate(segs):
        end = segs[i + 1]["start"] if i + 1 < len(segs) else len(text)
        s["text"] = text[s["start"]:end].strip()
        s["share"] = round(s["start"] / len(text), 4)
    return segs


def _norm(text: str) -> str:
    t = re.sub(r"^\s*(hey |ok |okay )?basil[, ]+", "", text.strip().lower())
    return " ".join(re.sub(r"[^\w' ]+", " ", t).split())


_NEXT = re.compile(r"^(?:next|skip|skip (?:it|this|that|ahead)|next (?:chapter|part|section|one)|move on|keep going)$")
_BACK = re.compile(r"^(?:back|go back|repeat (?:that|it)|say that again|again|rewind)$")
_JUMP = re.compile(r"^(?:skip|go|jump|take me) (?:to|ahead to) (?:the |my )?(?P<what>[\w' ]+)$")
_ALIASES = {"schedule": "schedule", "calendar": "schedule", "day": "schedule", "weather": "schedule",
            "needs you": "needs", "needs": "needs", "email": "needs", "emails": "needs", "mail": "needs",
            "inbox": "needs", "health": "health", "sleep": "health", "recovery": "health", "training": "health",
            "house": "house", "home": "house", "plan": "plan", "next step": "plan", "fresh start": "plan",
            "end": "end"}


class BriefingPlayer:
    def __init__(self, time_fn: Any = time.monotonic) -> None:
        self._time = time_fn
        self.text = ""
        self.segs: list[dict[str, Any]] = []
        self.started = 0.0
        self.offset = 0  # char where the current playback began

    def start(self, text: str) -> None:
        self.text = str(text or "").strip()
        self.segs = split(self.text)
        self.started, self.offset = self._time(), 0

    @property
    def active(self) -> bool:
        if not self.segs:
            return False
        spoken_s = (len(self.text) - self.offset) / CHARS_PER_S
        return self._time() - self.started <= spoken_s + ACTIVE_S

    def playing(self) -> int:
        """Index of the chapter that was playing at this moment (by elapsed time)."""
        pos = self.offset + (self._time() - self.started) * CHARS_PER_S
        idx = 0
        for i, s in enumerate(self.segs):
            if s["start"] <= pos:
                idx = i
        return idx

    def _from(self, idx: int, lead: str = "") -> str:
        s = self.segs[idx]
        self.started, self.offset = self._time(), s["start"]
        return (lead + self.text[s["start"]:]).strip()

    def answer(self, text: str, source: str) -> str | None:
        from .hold import PERSON

        if source not in PERSON or not self.active:
            return None
        t = _norm(text)
        jump = _JUMP.match(t)
        if jump:
            key = _ALIASES.get(jump.group("what").strip())
            if key is None:
                return None
            if key == "end":
                self.segs = []
                return "That's the briefing."
            idx = next((i for i, s in enumerate(self.segs) if s["key"] == key), None)
            if idx is None:
                return f"Nothing on {LABELS.get(key, key).lower()} in today's briefing."
            return self._from(idx, f"{self.segs[idx]['label']}. ")
        if _NEXT.match(t):
            idx = self.playing() + 1
            if idx >= len(self.segs):
                self.segs = []
                return "That was the end of the briefing."
            return self._from(idx, f"{self.segs[idx]['label']}. ")
        if _BACK.match(t):
            return self._from(self.playing())
        return None
