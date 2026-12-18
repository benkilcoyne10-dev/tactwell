"""Earcons: a short tone instead of a spoken "okay" (Dec 8, JARVIS research round 1, Alexa's Brief Mode).

A light or a plug switched by voice already shows on the HUD and in the room itself, so hearing "Lights on: living
room." adds a second of voice and nothing new. When the reply is only that kind of switch confirmation, the speaker
that heard the user plays ``done_tone()`` (two soft falling notes, about 0.2 s) and the words still go to the HUD.
Anything with news in it (a time, a failure, a question, the simulator's note, a thermostat number) is spoken as
before. ``BASIL_EARCONS=0`` turns it off.
"""
from __future__ import annotations

import io
import os
import re

# The instant path's switch confirmations (basil/cos/instant.py: _lights, _plug), and nothing after them
_LIGHTS = re.compile(r"^Lights (?:on|off|at \d{1,3}%): [a-z0-9 ,]+\.$")
_PLUG = re.compile(r"^[A-Z][a-z0-9 ]{0,40} (?:on|off)\.$")


def enabled() -> bool:
    return os.environ.get("BASIL_EARCONS", "1").strip().lower() not in ("0", "off", "false", "no")


def is_toggle_reply(reply: str) -> bool:
    """Is ``reply`` only "this switched on/off"? (No room names with capitals, no second sentence.)"""
    text = (reply or "").strip()
    return bool(text) and bool(_LIGHTS.match(text) or _PLUG.match(text))


def done_tone(rate: int = 22050) -> bytes:
    """"Done": two soft falling notes, 0.19 s, as a 16-bit mono WAV (the wake tone rises; this one settles)."""
    import array
    import math
    import wave

    samples = array.array("h")
    for hz, start, length in ((988.0, 0.0, 0.07), (740.0, 0.08, 0.11)):
        n0, n = int(start * rate), int(length * rate)
        while len(samples) < n0:
            samples.append(0)
        for i in range(n):
            fade = min(1.0, i / (0.01 * rate), (n - i) / (0.03 * rate))  # no clicks at either end
            samples.append(int(0.2 * 32767 * fade * math.sin(2 * math.pi * hz * i / rate)))
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(samples.tobytes())
    return out.getvalue()
