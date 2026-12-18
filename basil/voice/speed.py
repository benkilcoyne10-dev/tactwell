"""How fast Basil talks: one setting for every voice (Kokoro, Piper, the browser's), kept in Basil's own settings.

The user said Basil talks too slowly, so the default is 1.2 (20% faster than the voice's own pace). "Basil, talk faster",
"slow down" and "normal speed" change it by voice; Basil → Systems → This screen has the same.
"""
from __future__ import annotations

import re
from typing import Any

KEY = "voice.speed"
DEFAULT = 1.2
LOW, HIGH, STEP = 0.8, 1.6, 0.1
_FASTER = re.compile(r"^(?:talk|speak|go) (?:a (?:bit|little) )?faster$|^(?:speed up|faster please|hurry up)$")
_SLOWER = re.compile(r"^(?:talk|speak|go) (?:a (?:bit|little) )?slower$|^(?:slow down|slower please)$")
_NORMAL = re.compile(r"^(?:talk|speak) (?:at )?(?:a )?normal(?: speed| pace)?$|^normal speed$")


def get(db: Any) -> float:
    try:
        return max(LOW, min(HIGH, float(db.get_setting(KEY, "") or DEFAULT)))
    except ValueError:
        return DEFAULT


def top(tts: Any) -> float:
    """The fastest the active voice really goes: ElevenLabs stops at 1.2, the local voices at HIGH."""
    return min(HIGH, getattr(getattr(tts, "backend", tts), "MAX_SPEED", HIGH))


def set_speed(db: Any, tts: Any, value: float) -> float:
    value = round(max(LOW, min(top(tts), float(value))), 2)
    db.set_setting(KEY, str(value))
    if tts is not None:
        tts.speed = value
    return value


def answer(db: Any, tts: Any, text: str) -> str | None:
    t = re.sub(r"\s+", " ", re.sub(r"^\s*(hey |ok |okay )?basil[, ]+", "", text.strip().lower())).rstrip("?.! ")
    high = top(tts)
    now = min(get(db), high)
    if _FASTER.match(t):
        if now >= high:
            return "That's as fast as I go."
        return f"Faster: {set_speed(db, tts, now + STEP):g}×."
    if _SLOWER.match(t):
        if now <= LOW:
            return "That's as slow as I go."
        return f"Slower: {set_speed(db, tts, now - STEP):g}×."
    if _NORMAL.match(t):
        return f"Back to {set_speed(db, tts, 1.0):g}×, my natural pace."
    return None
