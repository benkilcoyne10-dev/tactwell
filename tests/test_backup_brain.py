"""The backup brain: when Claude can't be reached, a small model on the PC answers instead of Basil going silent."""
from __future__ import annotations

import asyncio
import threading
import time
from types import SimpleNamespace
from typing import Any

import pytest

from basil.brain.backup import BackupBrain, ClaudeUnavailable, claude_unreachable, history_from, phi35_prompt, reason
from basil.brain.engine import Brain
from basil.skills.registry import ToolRegistry


class APIConnectionError(Exception):
    pass


class AuthenticationError(Exception):
    status_code = 401


class BadRequest(Exception):
    def __init__(self, msg: str) -> None:
        super().__init__(msg)
        self.status_code = 400


def fake_streamer(reply: str = "Your flight leaves at 5:33 PM."):
    seen: dict[str, Any] = {}

    def run(prompt: str, max_new: int, on_piece) -> str:
        seen["prompt"], seen["max_new"] = prompt, max_new
        for word in reply.split(" "):
            on_piece(word + " ")
        return reply

    return run, seen


async def test_a_dropped_turn_stops_the_backup_model(bus) -> None:  # type: ignore[no-untyped-def]
    started, stopped = threading.Event(), threading.Event()

    def endless(prompt: str, max_new: int, on_piece) -> str:
        try:
            for _ in range(500):
                on_piece("word ")
                started.set()
                time.sleep(0.01)
            return "never dropped"
        except RuntimeError:
            stopped.set()
            raise

    turn = asyncio.create_task(BackupBrain(bus, streamer=endless).answer("hello", session="s", source="chat"))
    assert await asyncio.to_thread(started.wait, 5)
    turn.cancel()
    with pytest.raises(asyncio.CancelledError):
        await turn
    assert await asyncio.to_thread(stopped.wait, 3)


class FailingStream:
    def __init__(self, exc: Exception) -> None:
        self.exc = exc

    def stream(self, **kwargs: Any) -> Any:
        raise self.exc


def brain_with(settings, bus, exc: Exception | None, backup: BackupBrain | None) -> Brain:  # type: ignore[no-untyped-def]
    client = SimpleNamespace(beta=SimpleNamespace(messages=FailingStream(exc or RuntimeError("unused"))))
    brain = Brain(settings, ToolRegistry(), bus, client=client)
    brain.backup = backup
    return brain


def test_which_failures_mean_claude_is_unreachable() -> None:
    assert claude_unreachable(APIConnectionError("no route"))
    assert claude_unreachable(AuthenticationError("bad key"))
    assert claude_unreachable(BadRequest("Your credit balance is too low to access the Anthropic API."))
    assert claude_unreachable(ClaudeUnavailable("no key"))
    assert claude_unreachable(TimeoutError())
    assert not claude_unreachable(ValueError("a bug in Basil's own turn"))
    assert not claude_unreachable(BadRequest("messages: roles must alternate"))  # Basil's bug, not Claude's absence
    assert reason(BadRequest("credit balance is too low")) == "the Anthropic account is out of credit"
    assert reason(APIConnectionError()) == "I can't reach the internet"
    assert reason(AuthenticationError()) == "the Anthropic API key was refused"


async def test_no_internet_the_backup_answers_and_says_so_once(settings, bus, recorder) -> None:  # type: ignore[no-untyped-def]
    run, seen = fake_streamer()
    brain = brain_with(settings, bus, APIConnectionError("Connection error."), BackupBrain(bus, streamer=run))
    first = await brain.ask("When does my flight leave?", session="phone", source="voice")
    assert first.backup and first.stop_reason == "backup"
    assert first.text.startswith("Quick note: I can't reach the internet, so I'm on my backup brain")
    assert first.text.endswith("Your flight leaves at 5:33 PM.")
    assert seen["max_new"] == 140 and "speaking out loud" in seen["prompt"]
    assert "When does my flight leave?" in seen["prompt"]
    streamed = "".join(e["delta"] for e in recorder.of("brain.text"))
    assert "5:33" in streamed  # spoken as it comes, like Claude's words
    done = recorder.of("brain.done")[-1]
    assert done["backup"] is True and not recorder.of("brain.error")
    second = await brain.ask("And when do I land?", session="phone", source="chat")
    assert not second.text.startswith("Quick note")  # said once per conversation
    assert "When does my flight leave?" in seen["prompt"]  # the conversation so far goes along
    convo = brain.conversation("phone").messages
    assert [m["role"] for m in convo if m["role"] in ("user", "assistant")] == ["user", "assistant", "user", "assistant"]


async def test_no_api_key_goes_straight_to_the_backup(settings, bus, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    run, _ = fake_streamer("Hello.")
    brain = Brain(settings, ToolRegistry(), bus)  # no client, no key
    brain.backup = BackupBrain(bus, streamer=run)
    reply = await brain.ask("hi", session="phone", source="chat")
    assert reply.backup and "Claude isn't set up on this PC" in reply.text


async def test_a_bug_still_shows_as_an_error(settings, bus, recorder) -> None:  # type: ignore[no-untyped-def]
    run, _ = fake_streamer()
    brain = brain_with(settings, bus, KeyError("bad tool schema"), BackupBrain(bus, streamer=run))
    with pytest.raises(KeyError):
        await brain.ask("hi", session="phone", source="chat")
    assert recorder.of("brain.error") and brain.conversation("phone").messages == []


async def test_without_a_backup_nothing_changes(settings, bus, recorder) -> None:  # type: ignore[no-untyped-def]
    brain = brain_with(settings, bus, APIConnectionError("down"), None)
    with pytest.raises(APIConnectionError):
        await brain.ask("hi", session="phone", source="chat")
    assert recorder.of("brain.error")


async def test_if_the_backup_fails_too_claudes_error_is_reported(settings, bus, recorder) -> None:  # type: ignore[no-untyped-def]
    def broken(prompt: str, max_new: int, on_piece) -> str:
        raise RuntimeError("model file damaged")

    brain = brain_with(settings, bus, APIConnectionError("down"), BackupBrain(bus, streamer=broken))
    with pytest.raises(APIConnectionError):
        await brain.ask("hi", session="phone", source="chat")
    assert recorder.of("brain.error") and brain.conversation("phone").messages == []


def test_the_backup_has_no_tools_and_knows_its_limits() -> None:
    from basil.brain import backup

    assert "can't take actions" in backup.SYSTEM and "Never invent" in backup.SYSTEM
    assert "don't calculate new ones" in backup.SYSTEM  # the math is done in code
    prompt = phi35_prompt("SYS", [("user", "a"), ("assistant", "b")], "c")
    assert prompt == "<|system|>\nSYS<|end|>\n<|user|>\na<|end|>\n<|assistant|>\nb<|end|>\n<|user|>\nc<|end|>\n<|assistant|>\n"


def test_history_leaves_out_context_and_tool_blocks() -> None:
    messages = [{"role": "user", "content": [{"type": "text", "text": "<context>\nsecret\n</context>"},
                                             {"type": "text", "text": "hello"}]},
                {"role": "system", "content": "context"},
                {"role": "assistant", "content": [{"type": "tool_use", "id": "t", "name": "x", "input": {}},
                                                  {"type": "text", "text": "hi there"}]},
                {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t", "content": "data"}]}]
    assert history_from(messages) == [("user", "hello"), ("assistant", "hi there")]


def test_ready_needs_the_model_and_the_engine(tmp_path, bus) -> None:  # type: ignore[no-untyped-def]
    assert not BackupBrain(bus, tmp_path / "nothing").ready
    (tmp_path / "m").mkdir()
    (tmp_path / "m" / "genai_config.json").write_text("{}")
    import importlib.util

    assert BackupBrain(bus, tmp_path / "m").ready == (importlib.util.find_spec("onnxruntime_genai") is not None)


def test_trip_facts_do_the_math_so_the_model_doesnt_have_to() -> None:
    from basil.brain.backup import trip_text

    legs = [{"from": {"code": "DEN", "name": "Denver"}, "to": {"code": "ORD", "name": "O'Hare"},
             "start": "2026-11-27T17:33:00-06:00", "end": "2026-11-27T19:52:00-06:00", "flight": "AA 4482"},
            {"from": {"code": "ORD", "name": "O'Hare"}, "to": {"code": "SGF", "name": "Springfield"},
             "start": "2026-11-27T23:00:00-06:00", "end": "2026-11-28T00:16:00-06:00", "flight": "AA 3527"}]
    text = trip_text(legs)
    assert "Layover at O'Hare: 3 h 8 min." in text  # the small model said 8 h 45 min
    assert "departs Friday November 27 at 5:33 PM, arrives 7:52 PM" in text
    assert "arrives Saturday November 28 at 12:16 AM" in text  # and it put the landing on the wrong day
    assert trip_text([]) == ""


async def test_basil_looks_things_up_for_it() -> None:
    from basil.brain.backup import facts_for
    from basil.skills.registry import Tool, obj_schema

    reg, calls = ToolRegistry(), []

    def tool(name: str, out: Any, fail: bool = False):
        async def handler(a: dict[str, Any], c: Any) -> Any:
            calls.append((name, a, c.source))
            if fail:
                raise RuntimeError("offline")
            return out
        reg.register(Tool(name, name, obj_schema({"offset_days": {"type": "integer"}}), handler))

    tool("local_weather", {"now": "28F, light snow"})
    tool("calendar_events", [{"title": "Fiber install", "start": "08:00"}])
    tool("packages", {}, fail=True)

    async def trip() -> str:
        return "Flights: AA 4482 departs 5:33 PM. Layover at O'Hare: 3 h 8 min."

    facts = await facts_for("Do I need a coat in Springfield tonight, and how long is my layover?", reg, trip)
    assert facts.startswith("Flights:") and "28F, light snow" in facts
    assert "calendar events (today)" in facts and "calendar events (tomorrow)" in facts  # "tonight" checks both
    assert {c[2] for c in calls} == {"backup"}  # read-only lookups, run as Basil, never as the user
    assert await facts_for("tell me a joke", reg, trip) == ""  # nothing to look up
    assert "packages" not in await facts_for("where's my amazon package?", reg)  # a failed lookup is left out


async def test_the_answer_carries_the_facts(bus) -> None:  # type: ignore[no-untyped-def]
    run, seen = fake_streamer("You land at 12:16 AM.")
    backup = BackupBrain(bus, streamer=run)

    async def lookups(q: str) -> str:
        return "Flights: AA 3527 lands Saturday November 28 at 12:16 AM."

    backup.lookups = lookups
    await backup.answer("When do I land?", session="s", source="voice", context="Now: Friday 11 AM.")
    assert "Facts from Basil's records" in seen["prompt"] and "lands Saturday November 28" in seen["prompt"]
    assert seen["prompt"].index("lands Saturday") < seen["prompt"].index("The user asks: When do I land?")


async def test_when_a_lookup_comes_back_empty_it_never_guesses(bus) -> None:  # type: ignore[no-untyped-def]
    from basil.brain.backup import CANT_CHECK, needs_lookup

    run, seen = fake_streamer("You land at 3:45 PM.")  # what the model would have made up
    backup = BackupBrain(bus, streamer=run)

    async def nothing(q: str) -> str:
        return ""

    backup.lookups = nothing
    out = await backup.answer("When do I land in Springfield?", session="s", source="voice")
    assert out == CANT_CHECK and "prompt" not in seen  # the model wasn't asked at all
    first = await backup.answer("What's the weather tonight?", session="s2", source="chat", first=True,
                                why="I can't reach the internet")
    assert first.startswith("Quick note: I can't reach the internet") and first.endswith(CANT_CHECK)
    chat = await backup.answer("Long day. TSA was brutal.", session="s3", source="chat")
    assert chat == "You land at 3:45 PM." and "prompt" in seen  # small talk still goes to the model
    assert needs_lookup("When do I land?") and needs_lookup("is it cold in springfield")
    assert not needs_lookup("today was a long one") and not needs_lookup("tell a joke")


def test_settings_default_is_off_for_tests_and_on_for_basil() -> None:
    from basil.config import Settings

    assert Settings().backup_model == ""
    assert Settings.from_env({}, dotenv=None).backup_model == "models/phi-3.5-mini-int4"


def test_a_reply_that_breaks_mid_stream_counts_as_unreachable() -> None:
    import httpx2 as httpx

    class APIStatusError(Exception):
        status_code = 200
        body = {"type": "error", "error": {"type": "overloaded_error", "message": "zz-test"}}

    assert claude_unreachable(APIStatusError("zz-test"))
    assert claude_unreachable(httpx.ReadError("zz-test")) and claude_unreachable(httpx.RemoteProtocolError("zz-test"))
    APIStatusError.body = {"type": "error", "error": {"type": "invalid_request_error"}}
    assert not claude_unreachable(APIStatusError("zz-test"))
