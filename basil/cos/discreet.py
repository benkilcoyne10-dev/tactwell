"""Discreet mode: the user is in public, so Basil answers on their phone in text only until the user says otherwise.

On with "Basil, discreet mode" or "I'm in public"; off with "you can talk now" or "discreet mode off" (or the chip on
the HUD). No time limit. Only the phone goes quiet: the house speakers and wall stations aren't in public with him,
so alerts there still sound. The phone app speaks with its own voice when a reply carries no audio, so it gets a
moment of silence instead (``SILENCE``), and the words go to the phone as a soundless notification.
"""
from __future__ import annotations

import io
import re
import wave
from typing import Any

from .driving import PERSON_SOURCES

KEY = "discreet.on"
PHONE_LABELS = ("Android phone", "iPhone")  # how PushToggle.tsx names a phone's subscription

_ON = re.compile(r"^(?:(?:go )?discreet(?: mode)?(?: on)?|(?:turn on|start) discreet mode|i'?m in public|"
                 r"text only(?: mode)?)$", re.I)
_OFF = re.compile(r"^(?:discreet mode off|(?:turn off|stop|end) discreet mode|you can (?:talk|speak)(?: now| again)?|"
                  r"i'?m not in public(?: anymore)?)$", re.I)


def _silence() -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\0\0" * 1600)  # 0.1 s
    return buf.getvalue()


SILENCE = _silence()


class Discreet:
    def __init__(self, db: Any, bus: Any = None) -> None:
        self.db, self.bus = db, bus

    @property
    def active(self) -> bool:
        return self.db.get_setting(KEY, "") == "1"

    async def set(self, on: bool, source: str) -> dict[str, Any]:
        if source not in PERSON_SOURCES:
            return {"ok": False, "reason": "Only the user turns discreet mode on or off."}
        was = self.active
        self.db.set_setting(KEY, "1" if on else "")
        if self.bus is not None and was != on:
            await self.bus.publish("discreet.changed", {"active": on})
        return {"ok": True, "active": on}

    async def instant(self, t: str, person: bool) -> tuple[str, str] | None:
        if not person:
            return None
        if _ON.match(t):
            await self.set(True, "voice")
            return "Discreet mode on. Text only on your phone until you say you can talk.", "discreet_on"
        if _OFF.match(t):
            if not self.active:
                return "I can already talk.", "discreet_off"
            await self.set(False, "voice")
            return "Discreet mode off.", "discreet_off"
        return None
