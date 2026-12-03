"""The welcome-home surprise: armed once, fired by the first sign the user's home, never twice, never over his music."""
from __future__ import annotations

from datetime import date, datetime
from types import SimpleNamespace
from typing import Any

from basil.cos.welcome import KEY, WelcomeHome


class Clock:
    def __init__(self) -> None:
        self.at = datetime(2026, 11, 28, 17, 50)

    def now(self) -> datetime:
        return self.at


class Spotify:
    def __init__(self, song: dict[str, Any] | None = None, busy: bool = False) -> None:
        self.song, self.busy = song, busy
        self.played: list[str] = []

    async def song_of_the_day(self) -> dict[str, Any] | None:
        return self.song

    async def play_on_pc(self, uri: str, volume: int = 40) -> bool:
        if self.busy:
            return False
        self.played.append(uri)
        return True


def make(db, spotify: Spotify | None = None, quiet: bool = False):  # type: ignore[no-untyped-def]
    said: list[str] = []
    clock = Clock()

    async def say(text: str) -> None:
        said.append(text)

    async def sleep(_: float) -> None:
        return None

    w = WelcomeHome(db, clock, say, spotify=spotify, quiet_fn=lambda: quiet, move_in=lambda: date(2026, 12, 1),
                    built=lambda: 9, sleep_fn=sleep)
    return w, clock, said


SONG = {"title": "next to you", "artist": "Jey Vazz and Jaxxtone", "uri": "spotify:track:abc"}


async def test_the_first_sign_hes_home_fires_it_once(db) -> None:  # type: ignore[no-untyped-def]
    sp = Spotify(SONG)
    w, clock, said = make(db, sp)
    assert await w.arrived("pc") is False  # not armed
    w.arm("2026-11-28T15:30")
    assert await w.arrived("pc") is False  # armed a moment ago: never on the restart that armed it
    clock.at = datetime(2026, 11, 28, 21, 40)
    await w.on_event(SimpleNamespace(topic="bluetooth.changed",
                                     data={"devices": [{"name": "Pixel 10", "kind": "phone", "connected": True}]}))
    assert len(said) == 1 and sp.played == ["spotify:track:abc"]
    text = said[0]
    assert text.startswith("Welcome home, the user.") and "9 new things" in text and "3 days until move-in" in text
    assert text.endswith("here's next to you.")
    await w.on_event(SimpleNamespace(topic="presence.changed", data={"state": "home"}))
    assert len(said) == 1 and db.get_setting(KEY) == ""  # never twice


async def test_quiet_hours_and_his_own_music_are_respected(db) -> None:  # type: ignore[no-untyped-def]
    sp = Spotify(SONG)
    w, clock, said = make(db, sp, quiet=True)
    w.arm()
    clock.at = datetime(2026, 11, 28, 23, 30)
    assert await w.arrived("presence") is True
    assert sp.played == [] and "here's" not in said[0]  # late: the words, softly, and no song
    busy = Spotify(SONG, busy=True)
    w2, clock2, said2 = make(db, busy)
    w2.arm()
    clock2.at = datetime(2026, 11, 28, 21, 0)
    assert await w2.arrived("pc") is True and busy.played == []  # music already on somewhere: left alone


async def test_it_lapses_and_ignores_other_events(db) -> None:  # type: ignore[no-untyped-def]
    w, clock, said = make(db)
    w.arm()
    clock.at = datetime(2026, 11, 28, 20, 0)
    await w.on_event(SimpleNamespace(topic="presence.changed", data={"state": "away"}))
    await w.on_event(SimpleNamespace(topic="bluetooth.changed", data={"devices": [{"kind": "input", "connected": True}]}))
    assert said == []
    clock.at = datetime(2026, 12, 1, 9, 0)  # three days later: it lapsed on its own
    assert await w.arrived("pc") is False
