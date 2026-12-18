"""Alone or not: a voice station is personal only when every signal that can speak says so. Doubt is discreet."""
from __future__ import annotations

import asyncio
import logging
from types import SimpleNamespace
from typing import Any

import pytest

from basil.cos.alone import Alone
from basil.cos.closeness import Closeness, channel_line

NOW = 1_800_000_000.0


class Home:
    def __init__(self, rooms: Any = None, people: Any = ("home",), connected: bool = True) -> None:
        self.states = {f"person.p{i}": {"state": s} for i, s in enumerate(people)}
        self.rooms = {"office": {"motion": True, "last_motion": "x"}, "kitchen": {"motion": False, "last_motion": "x"},
                      "hall": {"motion": False, "last_motion": None}} if rooms is None else rooms
        self.connected = connected

    async def get_state(self) -> dict[str, Any]:
        return {"connected": self.connected, "rooms": self.rooms}


class Bluetooth:
    available = True

    def __init__(self, others: int = 0, error: str = "") -> None:
        self.mine, self.error = {"kind": "phone", "name": "Pixel", "connected": True}, error
        self.devices = [self.mine, {"kind": "audio", "name": "Speaker", "connected": True},
                        *({"kind": "phone", "name": f"Guest {i}", "connected": True} for i in range(others))]

    def phone(self) -> Any:
        return self.mine

    def connected(self) -> list[dict[str, Any]]:
        return self.devices


class Google:
    name = "google"

    def __init__(self, titles: Any = ("Lift: push", "VBOC call"), fail: bool = False, slow: bool = False) -> None:
        self.titles, self.fail, self.slow, self.calls = titles, fail, slow, 0

    async def events(self, start: Any, end: Any) -> list[dict[str, Any]]:
        self.calls += 1
        if self.fail:
            raise OSError("calendar down")
        if self.slow:
            await asyncio.sleep(5)
        return [{"title": t} for t in self.titles]


def house(clock: Any, **over: Any) -> Alone:
    parts: dict[str, Any] = {"presence": SimpleNamespace(state="home"),
                             "guest": SimpleNamespace(status=lambda: {"on": False}), "home": Home(),
                             "bluetooth": Bluetooth(), "voice": SimpleNamespace(overheard_at=NOW - 16 * 60),
                             "google": Google()}
    return Alone(clock, **{**parts, **over}, time_fn=lambda: NOW)


async def test_every_signal_clear_is_alone_and_the_reason_is_only_logged(clock, caplog) -> None:  # type: ignore[no-untyped-def]
    with caplog.at_level(logging.DEBUG, logger="basil.cos.alone"):
        out = await house(clock).read("office")
    assert out["alone"] is True and out["reason"].startswith("personal:")
    assert all(v is True for v in out["signals"].values()) and len(out["signals"]) == 7
    assert "alone: personal:" in caplog.text and "station office" in caplog.text


@pytest.mark.parametrize("signal, over", [
    ("presence", {"presence": SimpleNamespace(state="away")}),  # a voice at home while they're out isn't theirs
    ("guest", {"guest": SimpleNamespace(status=lambda: {"on": True})}),
    ("people", {"home": Home(people=("home", "home", "not_home"))}),
    ("motion", {"home": Home(rooms={"office": {"motion": True}, "kitchen": {"motion": True}})}),
    ("bluetooth", {"bluetooth": Bluetooth(others=1)}),
    ("heard", {"voice": SimpleNamespace(overheard_at=NOW - 5 * 60)}),  # their mom talking to someone else
    ("calendar", {"google": Google(("Lift: push", "Riley's parents visiting"))}),
    ("calendar", {"google": Google(("Plumber 2-4",))}),
])
async def test_any_signal_that_says_someone_else_means_discreet(clock, signal: str, over: dict[str, Any]) -> None:  # type: ignore[no-untyped-def]
    out = await house(clock, **over).read("office")
    assert out["alone"] is False and out["signals"][signal] is False
    assert out["reason"].startswith("discreet:") and signal in out["reason"]


@pytest.mark.parametrize("signal, over", [
    ("presence", {"presence": SimpleNamespace(state="unknown")}),
    ("people", {"home": Home(people=("home", "unavailable"))}),
    ("motion", {"home": Home(connected=False)}),
    ("bluetooth", {"bluetooth": Bluetooth(error="couldn't read Bluetooth")}),
    ("calendar", {"google": Google(fail=True)}),
    ("calendar", {"google": Google(slow=True)}),  # a spoken turn doesn't wait: no answer in time is doubt
    ("guest", {"guest": SimpleNamespace(status=lambda: 1 / 0)}),
])
async def test_a_signal_that_cant_be_read_means_discreet(clock, signal: str, over: dict[str, Any]) -> None:  # type: ignore[no-untyped-def]
    out = await house(clock, **over).read("office")
    assert out["alone"] is False and out["signals"][signal] is None and "couldn't read" in out["reason"]


async def test_unknown_defaults_to_discreet(clock) -> None:  # type: ignore[no-untyped-def]
    bare = await Alone(clock).read("office")  # nothing wired at all
    assert bare["alone"] is False and set(bare["signals"].values()) == {"n/a"}
    # they're home, no guest mode, a quiet mic: none of that can say whether anyone else is in the house
    out = await house(clock, home=None, bluetooth=None, google=None).read("office")
    assert out["alone"] is False and "nothing here can tell" in out["reason"]
    fixture = await house(clock, home=None, bluetooth=None, google=SimpleNamespace(name="fixture")).read()
    assert fixture["alone"] is False and fixture["signals"]["calendar"] == "n/a"


async def test_motion_goes_by_the_room_he_is_talking_in(clock) -> None:  # type: ignore[no-untyped-def]
    two = Home(rooms={"office": {"motion": True}, "kitchen": {"motion": True}, "hall": {"motion": False}})
    assert (await house(clock, home=two).read("office"))["alone"] is False
    one = Home(rooms={"office": {"motion": False, "last_motion": "x"}, "kitchen": {"motion": True}})
    assert (await house(clock, home=one).read("kitchen"))["alone"] is True  # their own room
    assert (await house(clock, home=one).read("office"))["alone"] is False  # someone in the kitchen
    assert (await house(clock, home=one).read("tablet"))["alone"] is True  # no sensor there: one busy room is theirs
    assert (await house(clock, home=two).read("tablet"))["alone"] is False
    none = Home(rooms={"office": {"motion": False, "last_motion": None}})
    assert (await house(clock, home=none).read("office"))["signals"]["motion"] == "n/a"  # no sensors: left out


async def test_the_calendar_is_read_once_per_quarter_hour(clock) -> None:  # type: ignore[no-untyped-def]
    google = Google()
    alone = house(clock, google=google)
    await alone.read("office")
    await alone.read("office")
    assert google.calls == 1


def test_the_station_mics_mark_speech_that_wasnt_for_basil() -> None:
    from basil.voice.pipeline import VoicePipeline

    voice = VoicePipeline.__new__(VoicePipeline)
    voice._time = lambda: NOW
    assert voice.overheard_at == 0.0
    voice._overheard("phone")  # the phone app's mic isn't the house
    assert voice.overheard_at == 0.0
    voice._overheard("living_room")
    assert voice.overheard_at == NOW


# ------------------------------------------------------------------ what the persona is told, both sides
class Mood:
    async def now(self) -> dict[str, Any]:
        return {"feeling": "proud", "why": "you knocked out 3 plan steps today", "also": []}


async def test_a_station_is_personal_only_while_he_is_alone(db, clock) -> None:  # type: ignore[no-untyped-def]
    with_company = Closeness(db, clock, mood=Mood(), alone=house(clock, bluetooth=Bluetooth(others=1)))
    assert await with_company.context("what time is it", "voice", "office") == [channel_line("shared")]
    unknown = Closeness(db, clock, mood=Mood(), alone=Alone(clock))
    assert await unknown.context("what time is it", "voice", "office") == [channel_line("shared")]
    assert db.get_setting("closeness.checkin_day", "") == ""  # nothing personal was spent out loud

    alone = Closeness(db, clock, mood=Mood(), alone=house(clock))
    lines = await alone.context("long day at work", "voice", "office")  # talking: a time check is an errand
    assert lines[0] == channel_line("alone") and "you noticed today" in lines[1]
    assert "personal:" not in "\n".join(lines) and "discreet" not in "\n".join(lines)  # the reason is never spoken
    assert await alone.context("and tomorrow?", "voice", "office") == [channel_line("alone")]  # no question out loud


async def test_private_channels_stay_personal_whoever_is_home(db, clock) -> None:  # type: ignore[no-untyped-def]
    busy = Closeness(db, clock, mood=Mood(), alone=house(clock, guest=SimpleNamespace(status=lambda: {"on": True})))
    assert "you noticed today" in (await busy.context("hey", "chat"))[1]
    assert (await busy.context("hey", "voice", "phone"))[0] == channel_line("private")
