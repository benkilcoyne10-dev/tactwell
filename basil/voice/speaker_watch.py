"""The music speaker on DUMMY's Bluetooth (the Edifier) dropping off, and coming back.

Nov 29: The user moved the Edifier D12 from the office to the kitchen, still on DUMMY's Bluetooth, and the link may drop
or stutter that far away. When it drops, Basil's announcements stop playing from the PC (they go to whatever screens
are open, like the tablet) and Spotify follows Windows to its next speaker. Neither should happen without a word: Basil
says once where the sound goes now, and notes quietly when the speaker is back.
"""
from __future__ import annotations

import logging
import time
from typing import Any, Awaitable, Callable

log = logging.getLogger(__name__)

SPEAK_EVERY_S = 30 * 60  # a link that keeps dropping is said out loud once per half hour; the rest are quiet notices


def friendly(endpoint: str) -> str:
    """Windows' name for a speaker, the way the user would say it: "Speakers (Senary Audio)" -> "Senary Audio",
    "LG ULTRAGEAR+ (HD Audio Driver for Display Audio)" -> "LG ULTRAGEAR+"."""
    name = " ".join(str(endpoint or "").split())
    for wrapper in ("Speakers (", "Headphones (", "Headset ("):
        if name.startswith(wrapper) and name.endswith(")"):
            return name[len(wrapper):-1].strip()
    return name.split(" (")[0].strip()


class SpeakerWatch:
    def __init__(self, notify: Callable[..., Awaitable[Any]], time_fn: Callable[[], float] = time.time) -> None:
        self.notify = notify  # notifier.notify(kind, text, speak=...)
        self._time = time_fn
        self.dropped = ""  # the speaker that dropped off, until it's back
        self._spoke_at = float("-inf")  # the last drop said out loud

    async def on_event(self, event: Any) -> None:
        """A ``bluetooth.changed`` event: devices whose connection flipped, and what sound played through before."""
        data = getattr(event, "data", None) or {}
        before = str(data.get("speaker_before") or "")
        for d in data.get("devices") or []:
            name = str(d.get("name") or "")
            if d.get("kind") != "audio" or not name:
                continue
            if not d.get("connected") and name == before:
                await self._dropped(name, friendly(str(data.get("default_out") or "")))
            elif d.get("connected") and name == self.dropped:
                self.dropped = ""
                log.info("speaker watch: the %s is back on Bluetooth", name)
                await self._tell(f"The {name} is back on Bluetooth: Spotify and my announcements play there again.",
                                 speak=False)

    async def _dropped(self, name: str, out: str) -> None:
        self.dropped = name
        where = f"Spotify on this PC plays through {out}" if out else "Spotify on this PC plays through its own speakers"
        text = (f"The {name} dropped off Bluetooth. Until it's back, my announcements play on the screens that are "
                f"open, like the tablet, and {where}.")
        now = self._time()
        speak = now - self._spoke_at >= SPEAK_EVERY_S
        if speak:
            self._spoke_at = now
        log.warning("speaker watch: the %s dropped off Bluetooth (sound now: %s)", name, out or "the PC")
        await self._tell(text, speak=speak)

    async def _tell(self, text: str, speak: bool) -> None:
        try:
            await self.notify("speaker", text, speak=speak)
        except Exception:  # noqa: BLE001 - a notice that fails is logged, never in the way
            log.exception("speaker watch: telling the user failed")
