"""Voice friction: two mics sending the same words got two answers; the simulator's clock and fake house
were taken for real. One question is answered once, and with the house off nothing invents a reading."""
from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import pytest

from basil.events import EventBus
from basil.hal.offline import MODE_KEY, HouseOffline, NoCameras, NoHome, chosen_mode
from basil.tools.house import summarize_state
from basil.voice.pipeline import VoicePipeline
from basil.voice.wakeword import WakeWordMatcher


class Brain:
    available = True

    def __init__(self) -> None:
        self.asked: list[str] = []

    async def ask(self, text: str, session: str, source: str, room: str) -> Any:
        self.asked.append(text)
        return SimpleNamespace(text=f"Answer {len(self.asked)}.")

    def current_turn(self, session: str) -> int:
        return 0


class STT:
    def __init__(self, text: str) -> None:
        self.text = text

    async def transcribe(self, audio: bytes) -> str:
        return self.text


class Speakers:
    supports_queue = False

    def __init__(self) -> None:
        self.stops = 0
        self.said: list[str] = []

    async def speak(self, room: Any, text: str, audio: Any = None, mime: str = "audio/wav", **kw: Any) -> dict:
        self.said.append(text)
        return {"spoken": True}

    async def stop(self, room: Any = None) -> None:
        self.stops += 1


class TTS:
    name = "browser"

    async def render(self, text: str) -> Any:
        return SimpleNamespace(text=text, spoken_text=text, audio=None, mime="text/plain")


def pipeline(now: list[float], heard: str = "Am I going to sleep at 10 AM?") -> tuple[VoicePipeline, Brain, Speakers]:
    brain, speakers = Brain(), Speakers()
    pipe = VoicePipeline(EventBus(), brain, STT(heard), TTS(), speakers, None, None, WakeWordMatcher(),
                         time_fn=lambda: now[0])
    return pipe, brain, speakers


async def test_two_mics_one_question_one_answer() -> None:
    now = [1000.0]
    pipe, brain, speakers = pipeline(now)
    first = await pipe.handle_audio(b"clip from the app window")
    now[0] += 0.2
    second = await pipe.handle_audio(b"clip from the browser tab")
    assert first.handled_by == "brain" and second.handled_by == "ignored"
    assert brain.asked == ["Am I going to sleep at 10 AM?"]
    assert speakers.stops == 1  # the copy didn't cut off the real answer


async def test_words_that_wont_be_answered_never_cut_basil_off() -> None:
    """Every 20 s clip from the HUD's open mic on the PC (song lyrics, a quiet room lifted by Chrome's
    auto-gain) stopped Basil's answer on the speakerphone mid-sentence. Only words that get an answer barge in."""
    now = [1000.0]
    pipe, brain, speakers = pipeline(now, heard="up in the clouds where the sun don't shine")
    shown: list[str] = []
    pipe.bus.subscribe("voice.transcript", lambda e: shown.append(e.data["text"]))
    stray = await pipe.handle_audio(b"lyrics", require_wake=True)
    assert stray.handled_by == "ignored" and speakers.stops == 0 and brain.asked == []
    assert shown == []  # lyrics never land in the chat as the user's words
    pipe.stt = STT("Hey Basil, tell me something good")
    now[0] += 1
    asked = await pipe.handle_audio(b"owner", require_wake=True)
    assert asked.handled_by != "ignored" and speakers.stops == 1
    pipe.stt = STT("and one more thing")  # inside the follow-up window: no wake word needed, so it barges in
    now[0] += 1
    await pipe.handle_audio(b"follow-up", require_wake=True)
    assert speakers.stops == 2


class CheckingBrain(Brain):
    """A brain whose small model answers the "was that meant for Basil?" check with ``verdict``."""

    def __init__(self, verdict: str | Exception) -> None:
        super().__init__()
        self.checks: list[str] = []
        outer = self

        class Messages:
            async def create(self, **kw: Any) -> Any:
                outer.checks.append(kw["messages"][0]["content"])
                if isinstance(verdict, Exception):
                    raise verdict
                return SimpleNamespace(content=[SimpleNamespace(text=verdict)], usage=None)

        self.client = SimpleNamespace(messages=Messages())


def checking(now: list[float], verdict: str | Exception) -> tuple[VoicePipeline, CheckingBrain]:
    brain = CheckingBrain(verdict)
    pipe = VoicePipeline(EventBus(), brain, STT("Hey Basil, how tall is the Eiffel Tower?"), TTS(), Speakers(), None,
                         None, WakeWordMatcher(), time_fn=lambda: now[0])
    return pipe, brain


async def test_a_follow_up_meant_for_someone_else_isnt_answered() -> None:
    """"mics still cant tell the difference between who im talking to". Words in the follow-up window
    with no wake word go past the small model first; talk meant for someone else gets no answer and closes the
    window, so the room's next words need "hey basil" again."""
    now = [1000.0]
    pipe, brain = checking(now, "other")
    assert (await pipe.handle_audio(b"q", require_wake=True)).handled_by != "ignored"  # opens the window
    pipe.stt = STT("did you feed the dog yet")
    now[0] += 2
    stray = await pipe.handle_audio(b"room", require_wake=True, implicit=True)
    assert stray.handled_by == "ignored" and len(brain.checks) == 1 and "did you feed the dog yet" in brain.checks[0]
    assert "the user had said to Basil: 'how tall is the Eiffel Tower?'" in brain.checks[0]  # the thread he was in
    assert len(brain.asked) == 1  # only the real question reached the brain
    pipe.stt = STT("and then we left")
    now[0] += 1
    assert (await pipe.handle_audio(b"more", require_wake=True, implicit=True)).handled_by == "ignored"
    assert len(brain.checks) == 1  # the window had closed: no wake word, no check, no answer


async def test_the_question_after_yes_is_never_checked() -> None:
    """"Hey Basil." got "Yes?", and the question after it was judged room talk and dropped: a bare
    "Yes?" never became Basil's last line, so the check had nothing to go on. What follows "Yes?" was asked for."""
    now = [1000.0]
    pipe, brain = checking(now, "other")
    pipe.stt = STT("Hey Basil.")
    first = await pipe.handle_audio(b"wake", require_wake=True)
    assert first.reply == "Yes?"
    pipe.stt = STT("what's the weather tomorrow")
    now[0] += 9  # he thought about it: past the old 8 s window, inside the new one
    out = await pipe.handle_audio(b"q", require_wake=True, implicit=True)
    assert out.handled_by != "ignored" and brain.checks == [] and brain.asked == ["what's the weather tomorrow"]


async def test_a_bare_wake_can_wait_for_the_question_and_yes_comes_only_if_none_does() -> None:
    now = [1000.0]
    pipe, brain = checking(now, "other")
    pipe.stt = STT("Hey Basil.")
    held = await pipe.handle_audio(b"wake", require_wake=True, hold_wake=True)
    assert held.handled_by == "wake_only" and held.reply == "" and pipe.speakers.said == []  # no "Yes?" yet
    pipe.stt = STT("what's on tomorrow")
    now[0] += 1
    out = await pipe.handle_audio(b"q", require_wake=False)
    assert out.handled_by != "ignored" and brain.checks == []  # the question that followed, asked for
    await pipe.acknowledge("kitchen")  # elsewhere nobody followed up: "Yes?" and the window opens
    assert pipe.speakers.said[-1] == "Yes?" and pipe._invited["kitchen"] > now[0]


async def test_an_answer_to_basils_own_question_is_never_checked() -> None:
    now = [1000.0]
    pipe, brain = checking(now, "other")
    await pipe.handle_audio(b"q", require_wake=True)
    pipe._last_reply["living_room"] = "Want me to add it to Monday?"
    assert await pipe.addressed("yeah do that", "living_room") and brain.checks == []


async def test_a_follow_up_meant_for_basil_is_answered_and_a_failed_check_drops_it() -> None:
    """Dec 7: with DNS out, a failed check counted every follow-up as the user's and room talk got answered. Now a
    failed check fails closed (unless it's right after a sure wake)."""
    for verdict, answered in (("basil", True), (RuntimeError("the API is down"), False)):
        now = [1000.0]
        pipe, brain = checking(now, verdict)
        await pipe.handle_audio(b"q", require_wake=True)
        pipe.stt = STT("and how about the one in Vegas")
        now[0] += 2
        out = await pipe.handle_audio(b"f", require_wake=True, implicit=True)
        assert (out.handled_by != "ignored") == answered and len(brain.checks) == 1, verdict
        assert len(brain.asked) == (2 if answered else 1), verdict
    pipe, brain = checking([1000.0], "other")
    assert await pipe.addressed("hey basil one more thing", "living_room") and brain.checks == []  # named: no check


async def test_the_same_words_later_are_a_new_question() -> None:
    now = [1000.0]
    pipe, brain, _ = pipeline(now)
    await pipe.handle_audio(b"a")
    now[0] += 6
    await pipe.handle_audio(b"b")
    assert len(brain.asked) == 2


async def test_typed_voice_text_is_deduped_too() -> None:
    now = [1000.0]
    pipe, _, _ = pipeline(now)
    assert (await pipe.handle_text("turn on the porch light")).handled_by == "brain"
    assert (await pipe.handle_text("Turn on the porch light.")).handled_by == "ignored"
    assert (await pipe.handle_text("what's the weather")).handled_by == "brain"


async def test_with_the_house_off_nothing_invents_a_reading() -> None:
    home = NoHome(EventBus())
    summary = summarize_state(await home.get_state())
    assert summary == {"connected": False, "note": summary["note"]} and "isn't connected" in summary["note"]
    for change in (home.set_lock("front", False), home.set_light("kitchen", on=True), home.set_garage(True),
                   home.set_thermostat(70), home.set_house_mode("away")):
        with pytest.raises(HouseOffline):
            await change
    assert await NoCameras(EventBus()).list_cameras() == []


def test_chosen_mode() -> None:
    off = SimpleNamespace(get_setting=lambda key, default="": "off")
    assert chosen_mode("simulator", off) == "off"
    assert chosen_mode("live", off) == "live"  # Home Assistant, once it's set up, always wins
    unset = SimpleNamespace(get_setting=lambda key, default="": "")
    assert chosen_mode("simulator", unset) == "simulator"


async def test_basil_with_the_house_off(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from aiohttp.test_utils import TestClient, TestServer

    from basil.app import BasilApp
    from basil.db import Database
    from basil.server import create_app
    from basil.skills.registry import ToolContext
    from tests.conftest import FakeAnthropic

    first = Database(settings.db_path)
    first.set_setting(MODE_KEY, "off")
    first.close()
    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    client = TestClient(TestServer(create_app(basil)))
    await client.start_server()
    try:
        assert basil.hardware.mode == "off" and basil.scenarios is None
        assert (await (await client.get("/api/ping")).json())["hardware"] == "off"
        assert (await client.post("/api/simulate/garage_open_2am")).status == 409  # no demo can move the clock
        assert basil.health.is_empty()  # no sample health data either
        ctx = ToolContext(source="chat")
        state = json.loads((await basil.registry.execute("get_house_state", {}, ctx)).content)
        assert state["connected"] is False
        light = await basil.registry.execute("set_light", {"room": "kitchen", "on": True}, ctx)
        assert "isn't connected" in light.content
    finally:
        await client.close()
        await basil.stop()
