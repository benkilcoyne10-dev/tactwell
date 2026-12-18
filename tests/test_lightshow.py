"""Light shows on fakes: show 1 (gentle, never below 70%), show 2 (a song on the PC and one named colour for every
bulb every 16 beats, Basil silent), "stop light show" back to warm 70%, one at a time, never from the HUD in quiet
hours, lights only. No real bulb, speaker or Spotify is touched."""
from __future__ import annotations

import asyncio
import random
from datetime import datetime
from typing import Any

import numpy as np
import pytest

from basil.cos.lightshow import BEATS, COLORS, DEFAULT_BPM, DEFAULT_SONG, LightShows, parse
from basil.events import EventBus
from basil.hal.homeassistant import HomeAssistantHome
from basil.hal.simulator import SimulatedHome
from tests.conftest import Recorder
from tests.test_voice import FakeBrain, FakeSTT, make, pcm_to_wav

BULBS = ["light.office_wiz_a20", "light.office_wiz_a19_2", "light.living_room_wiz_a19_4", "light.living_room_wiz_a19_3"]
WARM = {"color_temp_kelvin": 2700, "brightness_pct": 70, "transition": 3}


class Clock:
    def __init__(self, at: datetime = datetime(2026, 12, 10, 15, 0)) -> None:
        self.at = at

    def now(self) -> datetime:
        return self.at


class Timeline:
    """Fake time: sleeping moves the monotonic clock on at once."""

    def __init__(self) -> None:
        self.t = 0.0
        self.slept = 0.0

    def mono(self) -> float:
        return self.t

    async def sleep(self, s: float) -> None:
        self.t += s
        self.slept += s
        await asyncio.sleep(0)


class Spotify:
    def __init__(self, busy: bool = False, seconds: float = 60.0) -> None:
        self.busy, self.seconds = busy, seconds
        self.searched: list[str] = []
        self.played: list[tuple[str, int]] = []
        self.playing = True

    async def find_track(self, query: str) -> dict[str, Any] | None:
        self.searched.append(query)
        return {"uri": "spotify:track:rock", "title": "Rockin' Around The Christmas Tree", "artist": "Brenda Lee",
                "seconds": self.seconds}

    async def play_on_pc(self, uri: str, volume: int = 40) -> bool:
        if self.busy:
            return False
        self.played.append((uri, volume))
        return True

    async def player(self, fresh: bool = False) -> dict[str, Any]:
        return {"is_playing": self.playing}


def _house(calls: list[tuple[str, str, dict[str, Any]]], bulbs: list[str] = BULBS) -> HomeAssistantHome:
    home = HomeAssistantHome(EventBus(), "http://ha.test", "t", {
        "rooms": {"living_room": {"light": BULBS[2:]}}, "locks": {"front_door": "lock.front"},
        "garage": "cover.garage_door", "switches": {"plug 4": "switch.p4"}, "light_show": bulbs})

    async def call_service(domain: str, service: str, data: dict[str, Any]) -> None:
        calls.append((domain, service, data))

    home.call_service = call_service  # type: ignore[method-assign]
    return home


def _shows(calls: list, spotify: Spotify | None = None, at: datetime | None = None, bulbs: list[str] = BULBS):
    t = Timeline()
    shows = LightShows(_house(calls, bulbs), Clock(at or datetime(2026, 12, 10, 15, 0)), spotify,
                       sleep_fn=t.sleep, monotonic=t.mono, rng=random.Random(7))
    return shows, t


async def _finish(shows: LightShows) -> None:
    assert shows._task is not None
    await shows._task


# ------------------------------------------------------------------ the words
@pytest.mark.parametrize("words, want", [
    ("light show", ("start", 1, None, None)),
    ("Basil, light show.", ("start", 1, None, None)),
    ("light show 1", ("start", 1, None, None)),
    ("light show one", ("start", 1, None, None)),
    ("Hey Basil, light show 2", ("start", 2, None, None)),
    ("start the light show two please", ("start", 2, None, None)),
    ("lightshow too", ("start", 2, None, None)),
    ("light show 2 with Jingle Bell Rock", ("start", 2, "jingle bell rock", None)),
    ("light show 2, Jingle Bell Rock at 119 bpm", ("start", 2, "jingle bell rock", 119.0)),
    ("light show with silent night", ("start", 2, "silent night", None)),
    ("stop light show", ("stop", 0, None, None)),
    ("Basil, stop the light show", ("stop", 0, None, None)),
    ("turn off the light show", ("stop", 0, None, None)),
    ("what's a light show", None),
    ("light shows", None),
    ("turn on the lights", None),
    ("stop", None),
])
def test_the_words(words: str, want: Any) -> None:
    assert parse(words) == want


# ------------------------------------------------------------------ show 1
async def test_light_show_1_is_gentle_and_ends_warm() -> None:
    calls: list = []
    shows, t = _shows(calls)
    assert await shows.start(1) == "Here's light show 1."
    assert shows.running == 1 and not shows.hushing()
    await _finish(shows)
    assert shows.running == 0
    assert {(d, s) for d, s, _ in calls} == {("light", "turn_on")}  # lights only
    for _, _, data in calls:
        ids = data["entity_id"] if isinstance(data["entity_id"], list) else [data["entity_id"]]
        assert set(ids) <= set(BULBS)
        assert data["brightness_pct"] >= 70  # never below 70%
        assert data.get("transition", 0) >= 0.5  # fades, no strobe
    assert calls[-1][2] == {"entity_id": BULBS, **WARM}
    assert 50 <= t.slept <= 90  # about 75 seconds once the bulbs' own replies are counted


# ------------------------------------------------------------------ show 2
async def test_light_show_2_plays_the_song_and_changes_every_16_beats_in_one_named_colour() -> None:
    calls: list = []
    sp = Spotify(seconds=60)
    shows, t = _shows(calls, sp)
    said = await shows.start(2)
    assert said == "Light show 2, with Rockin' Around The Christmas Tree by Brenda Lee."
    assert sp.searched == [DEFAULT_SONG] and sp.played == [("spotify:track:rock", 45)]
    assert shows.hushing()
    await _finish(shows)
    steps, end = calls[:-1], calls[-1]
    assert end[2] == {"entity_id": BULBS, **WARM} and not shows.hushing()
    assert BEATS == 16
    hold = 16 * 60 / DEFAULT_BPM  # about 7 s
    assert len(steps) == pytest.approx((60 + 2) / hold, abs=1.5)
    names = {tuple(v): k for k, v in COLORS.items()}
    seen = []
    for _, _, data in steps:
        assert data["entity_id"] == BULBS  # every bulb together
        assert data["brightness_pct"] == 100 and data["transition"] == 0.3  # steady: no flashing
        seen.append(names[tuple(data["rgb_color"])])
    assert all(a != b for a, b in zip(seen, seen[1:]))  # every change is a new colour


async def test_light_show_2_stops_when_the_music_does() -> None:
    calls: list = []
    sp = Spotify(seconds=200)
    shows, t = _shows(calls, sp)
    await shows.start(2)
    for _ in range(50):
        await asyncio.sleep(0)
        if t.t > 20:
            sp.playing = False
            break
    await _finish(shows)
    assert t.t < 60 and calls[-1][2] == {"entity_id": BULBS, **WARM}


async def test_a_song_named_and_its_tempo() -> None:
    calls: list = []
    sp = Spotify(seconds=30)
    shows, _ = _shows(calls, sp)
    assert (await shows.answer("light show 2 with jingle bell rock at 120 bpm")).startswith("Light show 2")
    assert sp.searched == ["jingle bell rock"]
    await _finish(shows)
    assert len(calls) - 1 == pytest.approx(32 / 8.0, abs=1.5)  # 16 beats at 120 bpm: a colour every 8 s


async def test_spotify_busy_means_no_show_and_no_lights() -> None:
    calls: list = []
    shows, _ = _shows(calls, Spotify(busy=True))
    said = await shows.start(2)
    assert said.startswith("Spotify didn't start") and shows.running == 0 and calls == []
    shows2, _ = _shows(calls, None)
    assert "Spotify isn't connected" in await shows2.start(2) and calls == []


# ------------------------------------------------------------------ voice: silent for show 2
async def test_by_voice_show_2_starts_in_silence_and_basil_holds_his_notices(db, bus) -> None:  # type: ignore[no-untyped-def]
    from basil.clock import Clock as BasilClock
    from basil.cos.checkins import Notifier

    calls: list = []
    shows, _ = _shows(calls, Spotify(seconds=30))
    said: list[str] = []

    async def speak(text: str, room: str | None = None) -> dict[str, Any]:
        said.append(text)
        return {"spoken": True}

    notifier = Notifier(db, bus, BasilClock(), speak, "03:00", "03:01")
    notifier.light_show = shows
    assert await shows.answer("light show 2", by_voice=True) == ""
    held = await notifier.notify("reminder", "Trash goes out tonight.")
    assert held["held_for_quiet"] and said == []
    await notifier.notify("anomaly", "Water on the basement floor.", urgent=True)
    assert said == ["Water on the basement floor."]  # urgent still speaks
    await _finish(shows)
    assert not notifier.quiet()
    assert await shows.answer("light show 1", by_voice=True) == "Here's light show 1."  # show 1 may answer


async def test_voice_pipeline_says_nothing_for_show_2_and_never_asks_the_model(bus) -> None:  # type: ignore[no-untyped-def]
    rec = Recorder(bus)
    brain = FakeBrain("should not be asked")
    pipe, _, _ = make(bus, brain, FakeSTT("light show 2"))
    asked: list[str] = []

    async def runner(text: str) -> str | None:
        asked.append(text)
        return ""

    pipe.light_show_runner = runner  # type: ignore[attr-defined]
    result = await pipe.handle_audio(pcm_to_wav(np.zeros(1600)), room="living_room")
    assert asked == ["light show 2"] and result.reply == "" and brain.asked == []
    assert rec.of("voice.say") == []


# ------------------------------------------------------------------ one at a time, stop, quiet hours
async def test_one_show_at_a_time_and_stop_returns_warm() -> None:
    calls: list = []
    shows, _ = _shows(calls, Spotify(seconds=200))
    await shows.start(2)
    assert await shows.start(1) == "Light show 2 is already on. Say stop light show first."
    assert await shows.answer("stop light show") == "Light show 2 stopped. Back to warm light."
    assert shows.running == 0 and not shows.hushing() and shows._task is not None and shows._task.done()
    assert calls[-1][2] == {"entity_id": BULBS, **WARM}
    n = len(calls)
    await asyncio.sleep(0)
    assert len(calls) == n  # nothing after the stop
    assert await shows.stop() == "No light show was on. Lights are warm."


async def test_quiet_hours_only_by_voice() -> None:
    for at in (datetime(2026, 12, 10, 21, 0), datetime(2026, 12, 11, 7, 29)):
        calls: list = []
        shows, _ = _shows(calls, Spotify(seconds=10), at=at)
        assert (await shows.start(1)).startswith("It's quiet hours") and calls == []
        assert await shows.answer("light show 1") is not None and calls == []  # typed: still no
        assert await shows.answer("light show 1", by_voice=True) == "Here's light show 1."
        await _finish(shows)
    calls = []
    shows, _ = _shows(calls, at=datetime(2026, 12, 11, 7, 30))
    assert await shows.start(1) == "Here's light show 1."
    await _finish(shows)


# ------------------------------------------------------------------ lights only
async def test_only_listed_light_bulbs_and_only_light_settings() -> None:
    calls: list = []
    home = _house(calls, bulbs=["light.a", "switch.p4", "lock.front", "light.b"])
    assert home.light_show_bulbs() == 2
    await home.light_show({"rgb_color": [255, 0, 0], "brightness_pct": 100, "entity_id": "lock.front",
                           "effect": "strobe"})
    await home.light_show({"color_temp_kelvin": 2700}, 3)
    assert calls == [("light", "turn_on", {"entity_id": ["light.a", "light.b"], "rgb_color": [255, 0, 0],
                                           "brightness_pct": 100}),
                     ("light", "turn_on", {"entity_id": "light.b", "color_temp_kelvin": 2700})]


async def test_a_house_without_show_bulbs_says_so() -> None:
    shows = LightShows(SimulatedHome(EventBus()), Clock())
    assert await shows.start(1) == "No bulbs are set for the light show yet."
    assert await shows.stop() == "No bulbs are set for the light show yet."
    calls: list = []
    none, _ = _shows(calls, bulbs=[])
    assert await none.start(1) == "No bulbs are set for the light show yet." and calls == []


async def test_a_bulb_that_doesnt_answer_never_stops_the_show() -> None:
    calls: list = []
    shows, _ = _shows(calls)
    real = shows.home.call_service

    async def flaky(domain: str, service: str, data: dict[str, Any]) -> None:
        if len(calls) % 5 == 0:
            calls.append(("fail", "", {}))
            raise OSError("bulb asleep")
        await real(domain, service, data)

    shows.home.call_service = flaky
    await shows.start(1)
    await _finish(shows)
    assert shows.errors > 0 and shows.running == 0


async def test_the_app_wires_voice_chat_and_the_notifier(settings, fake_client) -> None:  # type: ignore[no-untyped-def]
    from basil.app import BasilApp
    from basil.cos.hold import REQUEST_SOURCE

    app = BasilApp(settings, client=fake_client, background=False)
    try:
        assert app.notifier.light_show is app.light_shows
        heard: list[tuple[str, bool]] = []

        async def answer(text: str, by_voice: bool = False) -> str | None:
            heard.append((text, by_voice))
            return "" if by_voice else "Light show 2, with a song."

        app.light_shows.answer = answer  # type: ignore[method-assign]
        assert await app.voice.light_show_runner("light show 2") == ""  # type: ignore[attr-defined]
        token = REQUEST_SOURCE.set("hud")
        try:
            assert await app.run_protocol_text("light show 2") == "Light show 2, with a song."
        finally:
            REQUEST_SOURCE.reset(token)
        token = REQUEST_SOURCE.set("autonomous")  # nobody asked: never a show
        try:
            await app.run_protocol_text("light show 2")
        finally:
            REQUEST_SOURCE.reset(token)
        assert heard == [("light show 2", True), ("light show 2", False)]
    finally:
        app.db.close()
