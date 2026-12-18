"""Light shows (the owner, Dec 10 2026), ported from their two working scripts.

- Light show 1: a gentle show (about 75 s with the bulbs' own replies) on the living room bulbs (slow fades, never below 70%), ending warm.
- Light show 2: a Christmas song from Spotify on this PC (out of the Edifier) with every bulb changing together to
  one clear, nameable colour every 16 beats (about 7 s), on a fixed tempo. The owner's grandma plays it as a colour game ("red!"):
  steady, no flashing, distinct colours. Basil says nothing while it runs: the voice reply is empty and the
  notifier holds anything non-urgent (urgent alerts still speak).

"light show 1", "light show 2 [with <song> [at <n> bpm]]", "light show" (= 1), "stop light show". Stop (and the end
of a show) returns the bulbs to warm 2700K at 70%. One show at a time, cancellable. From the HUD or chat never in
quiet hours (21:00-07:30); by voice whenever asked. Lights only: the bulbs listed under "light_show" in the
Home Assistant entity map, through ``home.light_show``. The song uses Spotify's ``play_on_pc``, which never takes
music away from the phone.
"""
from __future__ import annotations

import asyncio
import logging
import random
import re
import time
from contextlib import suppress
from typing import Any, Iterator

from .checkins import in_quiet_hours

log = logging.getLogger(__name__)

QUIET = ("21:00", "07:30")
WARM = {"color_temp_kelvin": 2700, "brightness_pct": 70, "transition": 3}
DEFAULT_SONG = "Rockin' Around The Christmas Tree Brenda Lee"
DEFAULT_BPM = 134.0
OTHER_BPM = 120.0  # shortcut: a song he names gets this tempo unless he says one ("at 110 bpm"); a tempo lookup if it drifts
VOLUME = 45
BEATS = 16  # beats each colour holds in show 2: slow enough for Grandma to name it (the owner, Dec 10: 16, not 8)
# Show 2's colours: one clear name each, nothing close to another
COLORS: dict[str, list[int]] = {"red": [255, 0, 0], "green": [0, 255, 0], "blue": [0, 60, 255],
                                "yellow": [255, 200, 0], "purple": [150, 0, 255], "orange": [255, 90, 0],
                                "pink": [255, 40, 120]}
WHEEL = [[255, 40, 40], [255, 140, 0], [255, 220, 0], [60, 220, 80], [0, 170, 255], [90, 60, 255], [200, 60, 220]]

_NUM = {"1": 1, "one": 1, "won": 1, "2": 2, "two": 2, "too": 2, "to": 2}
_STOP = re.compile(r"^(?:stop|end|cancel|turn off|finish)(?: the)? light ?show(?: (?:1|2|one|two|too|to))?$")
_START = re.compile(r"^(?:(?:start|play|run|do|begin|put on|show me)(?: the| a)? )?light ?show"
                    r"(?: (?:number )?(1|2|one|two|too|to|won)\b)?(?: (?:with|to|playing|song) )?(.*)$")
_BPM = re.compile(r"\s*(?:at )?(\d{2,3}) ?(?:bpm|beats(?: a| per)? minute)$")


def parse(text: str) -> tuple[str, int, str | None, float | None] | None:
    """("stop", 0, None, None) | ("start", 1 or 2, song or None, bpm or None) | None when it isn't a light show."""
    norm = re.sub(r"\s+", " ", re.sub(r"[^a-z0-9' ]+", " ", text.lower())).strip()
    norm = re.sub(r"^(?:(?:hey |ok |okay )?basil |can you |could you |please |let's |lets )+|(?: please| basil)+$",
                  "", norm).strip()
    if _STOP.match(norm):
        return "stop", 0, None, None
    m = _START.match(norm)
    if not m:
        return None
    rest, bpm = m.group(2).strip(), None
    b = _BPM.search(rest)
    if b:
        bpm, rest = float(b.group(1)), rest[:b.start()].strip()
    rest = re.sub(r"^(?:please|now)$", "", rest).strip()
    which = _NUM.get(m.group(1) or "", 0)
    if rest and which == 0:
        if len(rest.split()) < 2:
            return None  # "light show tonight", "light shows": not a request to run one
        which = 2  # a song named: that's show 2
    return "start", which or 1, (rest or None) if which == 2 else None, bpm if which == 2 else None


def show_one(n: int) -> Iterator[tuple[int | None, dict[str, Any] | None, float]]:
    """Light show 1 as steps: (bulb index or None for all, light data or None for a pause, seconds after)."""
    yield None, {"rgb_color": [255, 80, 20], "brightness_pct": 70, "transition": 2}, 3
    for colour, after in (([255, 90, 30], 2), ([255, 170, 70], 3)):  # a sunrise sweep, bulb by bulb
        for b in range(n):
            yield b, {"rgb_color": colour, "brightness_pct": 70, "transition": 2}, 0.8
        yield None, None, after
    for i in range(len(WHEEL) + 3):  # a slow rainbow wave: each bulb one colour behind the next
        for b in range(n):
            yield b, {"rgb_color": WHEEL[(i + b) % len(WHEEL)], "brightness_pct": 70, "transition": 1.5}, 0.15
        yield None, None, 1.8
    for colour in ([0, 120, 255], [150, 90, 255]):  # ocean, then lavender, breathing
        yield None, {"rgb_color": colour, "brightness_pct": 100, "transition": 2}, 2.5
        yield None, {"rgb_color": colour, "brightness_pct": 70, "transition": 2}, 2.5
    for _ in range(2):  # a golden chase
        for b in range(n):
            yield b, {"rgb_color": [255, 200, 90], "brightness_pct": 100, "transition": 0.5}, 0.6
            yield b, {"rgb_color": [255, 150, 50], "brightness_pct": 70, "transition": 0.5}, 0


class LightShows:
    def __init__(self, home: Any, clock: Any, spotify: Any = None, sleep_fn: Any = None, monotonic: Any = None,
                 rng: random.Random | None = None) -> None:
        self.home, self.clock, self.spotify = home, clock, spotify
        self._sleep = sleep_fn or asyncio.sleep
        self._mono = monotonic or time.monotonic
        self._rng = rng or random.Random()
        self.running = 0  # 0, 1 or 2
        self.song = ""
        self.color = ""  # show 2's colour right now, by name
        self.errors = 0
        self._task: asyncio.Task[Any] | None = None
        self._body: Any = None

    # ------------------------------------------------------------------ what the rest of Basil asks
    def hushing(self) -> bool:
        """True while light show 2 plays: Basil keeps quiet (the notifier holds anything non-urgent)."""
        return self.running == 2

    def status(self) -> dict[str, Any]:
        return {"running": self.running or None, "song": self.song, "color": self.color}

    def _bulbs(self) -> int:
        try:
            return int(self.home.light_show_bulbs())
        except Exception:  # noqa: BLE001 - a house without the list (the simulator)
            return 0

    async def answer(self, text: str, by_voice: bool = False) -> str | None:
        """A light show request's reply, or None when the words aren't one. By voice, show 2 starts in silence."""
        asked = parse(text)
        if asked is None:
            return None
        kind, which, song, bpm = asked
        if kind == "stop":
            return await self.stop()
        said = await self.start(which, song, bpm, by_voice=by_voice)
        return "" if by_voice and self.running == 2 and which == 2 else said

    # ------------------------------------------------------------------ start and stop
    async def start(self, which: int, song: str | None = None, bpm: float | None = None,
                    by_voice: bool = False) -> str:
        if self.running:
            return f"Light show {self.running} is already on. Say stop light show first."
        if not by_voice and in_quiet_hours(self.clock.now(), *QUIET):
            return "It's quiet hours, so no light show from here. Ask me out loud if you want one anyway."
        n = self._bulbs()
        if not n:
            return "No bulbs are set for the light show yet."
        self.running, self.errors = which, 0  # taken now: a second request while Spotify answers waits its turn
        try:
            if which == 1:
                body = self._steps(show_one(n))
                said = "Here's light show 1."
            else:
                if self.spotify is None:
                    raise _NoShow("Spotify isn't connected, so light show 2 can't start.")
                track = await self.spotify.find_track(song or DEFAULT_SONG)
                if not track:
                    raise _NoShow(f"I couldn't find {song} on Spotify.")
                if not await self.spotify.play_on_pc(track["uri"], volume=VOLUME):
                    raise _NoShow("Spotify didn't start: something is already playing, or this PC isn't a Spotify "
                                  "device right now.")
                self.song = f"{track['title']} by {track['artist']}" if track.get("artist") else track["title"]
                body = self._show_two(float(track.get("seconds") or 180), bpm or (OTHER_BPM if song else DEFAULT_BPM))
                said = f"Light show 2, with {self.song}."
        except _NoShow as no:
            self.running, self.song = 0, ""
            return str(no)
        except Exception:  # noqa: BLE001 - Spotify's network: no show, and say so
            self.running, self.song = 0, ""
            log.warning("light show %s didn't start", which, exc_info=True)
            return f"Light show {which} didn't start: Spotify didn't answer."
        self._body = body
        self._task = asyncio.get_running_loop().create_task(self._play(body), name=f"light-show-{which}")
        log.info("light show %s started%s", which, f" ({self.song})" if self.song else "")
        return said

    async def stop(self) -> str:
        """Ends the show (if one is on) and returns the bulbs to warm 70%."""
        task, was = self._task, self.running
        if task is not None and not task.done():
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
            if self._body is not None:
                self._body.close()  # a show cancelled before its first step never ran its body
        self.running, self.song, self.color, self._body = 0, "", "", None
        if not self._bulbs():
            return "No bulbs are set for the light show yet."
        self.errors = 0
        await self._step(None, WARM)
        if self.errors:
            return "I stopped the show, but a bulb didn't answer when I set them back to warm."
        return f"Light show {was} stopped. Back to warm light." if was else "No light show was on. Lights are warm."

    # ------------------------------------------------------------------ the shows
    async def _play(self, body: Any) -> None:
        try:
            try:
                await body
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - a show that trips still ends warm
                log.warning("light show %s stopped early", self.running, exc_info=True)
            await self._step(None, WARM)
            if self.errors:
                log.info("light show %s: %d light errors", self.running, self.errors)
        finally:
            self.running, self.song, self.color = 0, "", ""

    async def _step(self, bulb: int | None, data: dict[str, Any] | None) -> None:
        if data is None:
            return
        try:
            await self.home.light_show(data, bulb)
        except Exception as exc:  # noqa: BLE001 - one bulb that doesn't answer never stops the show
            self.errors += 1
            if self.errors == 1:
                log.info("light show: a light didn't answer: %s", exc)

    async def _steps(self, steps: Iterator[tuple[int | None, dict[str, Any] | None, float]]) -> None:
        for bulb, data, after in steps:
            await self._step(bulb, data)
            if after:
                await self._sleep(after)

    async def _show_two(self, seconds: float, bpm: float) -> None:
        """Every bulb to one named colour every BEATS beats, until the song ends (or someone stops the music)."""
        hold = BEATS * 60 / bpm
        start, last, n, stopped = self._mono(), "", 0, 0
        while self._mono() - start < seconds + 2:
            name = self._rng.choice([c for c in COLORS if c != last])
            await self._step(None, {"rgb_color": COLORS[name], "brightness_pct": 100, "transition": 0.3})
            self.color, last, n = name, name, n + 1
            if n % 3 == 0 and self._mono() - start > 15:  # the song stopped (or was paused): the show stops too
                playing = await self._music_on()
                stopped = 0 if playing in (True, None) else stopped + 1
                if stopped >= 2:
                    break
            await self._sleep(max(0.0, start + n * hold - self._mono()))

    async def _music_on(self) -> bool | None:
        try:
            p = await self.spotify.player(fresh=True)
        except Exception:  # noqa: BLE001 - no answer is no reason to stop the show
            return None
        return bool(p and p.get("is_playing"))


class _NoShow(Exception):
    pass
