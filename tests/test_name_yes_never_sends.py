"""A passing "Name, yes." (the name alone, no "hey", no window open) never sends a waiting text; a real yes does.

Desk: the PC mic (handle_audio, which needs the wake word). Station: the server's handle_text (no wake word needed).
Both with wake by name off and on.
"""
from __future__ import annotations

import pytest

from basil import brand
from basil.events import EventBus
from basil.security import ConfirmationManager
from basil.voice.pipeline import VoicePipeline
from basil.voice.wakeword import for_name
from tests.test_barge_in import FakeSpeakers

PATHS = {"desk": {"require_wake": True}, "station": {"checked": True}}


async def _try(name: str, words: list[str], by_name: bool, path: str, window: bool = False) -> list[int]:
    brand.set_assistant(name)
    ran: list[int] = []

    async def send() -> dict[str, str]:
        ran.append(1)
        return {"status": "done"}
    room = "office" if path == "desk" else "tablet"
    conf = ConfirmationManager("")
    conf.request("phone_text", "text Sam: on my way", {}, send, turn_id=3, session=f"voice:{room}")
    bus = EventBus()
    pipe = VoicePipeline(bus, None, None, None, FakeSpeakers(bus), confirmations=conf,
                         wake=for_name(brand.assistant(), by_name))
    if window:  # "Should I send it?" was just said here: its follow-up window is open
        pipe._awake_until[room] = pipe._time() + pipe.follow_up_s
    for said in words:
        await pipe.handle_text(said, room, speak=False, **PATHS[path])
    return ran


@pytest.fixture(autouse=True)
def _name_back():  # type: ignore[no-untyped-def]
    yield
    brand.set_assistant(None)


@pytest.mark.parametrize("path", PATHS)
@pytest.mark.parametrize("by_name", [False, True])
@pytest.mark.parametrize("name,said", [("Jack", "Jack, yes."), ("Maple", "Okay Maple. Yes."), ("", "")])
async def test_the_name_alone_and_yes_sends_nothing(name: str, said: str, by_name: bool, path: str) -> None:
    who = name or brand.NAME  # "" is the default name
    assert await _try(who, [said or f"{who}, yes."], by_name, path) == []


@pytest.mark.parametrize("path", PATHS)
@pytest.mark.parametrize("by_name", [False, True])
@pytest.mark.parametrize("said", ["Yes.", "Jack, yes."])
async def test_a_yes_in_the_questions_open_window_sends(said: str, by_name: bool, path: str) -> None:
    assert await _try("Jack", [said], by_name, path, window=True) == [1]


@pytest.mark.parametrize("path", PATHS)
async def test_asked_again_then_yes_sends(path: str) -> None:
    assert await _try("Jack", ["Jack, yes.", "Yes."], False, path) == [1]
