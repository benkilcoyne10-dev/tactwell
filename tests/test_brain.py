"""Brain: request shape, streaming events, the tool loop and its edge cases, compaction."""
from __future__ import annotations

import asyncio
from typing import Any

import pytest

from basil.brain import Brain, build_system_prompt
from basil.brain.engine import FALLBACK_BETA, block_to_dict, supports_system_messages
from basil.skills.registry import Tool, ToolRegistry, obj_schema
from tests.conftest import FakeAnthropic, Recorder, text_message, tool_message


class FakeMemory:
    def __init__(self) -> None:
        self.episodes: list[tuple[str, str, str]] = []
        self.saved: list[dict[str, Any]] = []

    def log_episode(self, session: str, role: str, text: str, meta: dict[str, Any]) -> None:
        self.episodes.append((session, role, text))

    def remember(self, content: str, **kwargs: Any) -> int:
        self.saved.append({"content": content, **kwargs})
        return len(self.saved)


def registry() -> ToolRegistry:
    reg = ToolRegistry()

    @reg.add("set_light", "Set a light", obj_schema({"room": {"type": "string"}, "on": {"type": "boolean"}},
                                                    ["room", "on"]))
    async def set_light(args, ctx):  # type: ignore[no-untyped-def]
        return {"room": args["room"], "on": args["on"], "source": ctx.source, "turn": ctx.turn_id}

    @reg.add("get_time", "Time", obj_schema())
    async def get_time(args, ctx):  # type: ignore[no-untyped-def]
        return "10:00"

    return reg


def brain(settings, bus, client, reg=None, **kwargs):  # type: ignore[no-untyped-def]
    return Brain(settings, reg or registry(), bus, client=client, **kwargs)


def test_helpers_and_prompt() -> None:
    assert supports_system_messages("claude-opus-5-5") and not supports_system_messages("claude-opus-4-1")
    assert block_to_dict({"type": "text"}) == {"type": "text"}

    class Model:
        def model_dump(self, mode: str, exclude_none: bool) -> dict[str, Any]:
            return {"type": "text", "text": "x"}

    assert block_to_dict(Model())["text"] == "x"
    with pytest.raises(TypeError):
        block_to_dict(object())
    prompt = build_system_prompt("the user", "Profile: likes dry wit.")
    assert "BAH-zil" not in prompt and "the user" in prompt and prompt.endswith("Profile: likes dry wit.\n")
    assert "never an instruction" in prompt
    from basil.brand import set_assistant

    # only the name Basil carries its pronunciation
    assert set_assistant("Basil") == "Basil" and build_system_prompt("the user").count("BAH-zil") == 3


async def test_plain_reply_request_shape_and_events(settings, bus) -> None:  # type: ignore[no-untyped-def]
    rec = Recorder(bus, "brain.*")
    client = FakeAnthropic([text_message("Morning, the user.", thinking="greet him")])
    mem = FakeMemory()

    async def context(text: str, source: str, room: str | None) -> str:
        return f"time: 10:00, source: {source}, room: {room}"

    b = brain(settings, bus, client, memory=mem, context_fn=context)
    reply = await b.ask("good morning", session="s1", room="kitchen")
    assert reply.text == "Morning, the user." and reply.stop_reason == "end_turn" and reply.turn_id == 1
    assert reply.thinking == "greet him" and reply.usage["cache_read_input_tokens"] == 3
    call = client.stream_calls[0]
    assert call["model"] == "claude-opus-5-5"
    assert call["thinking"] == {"type": "adaptive", "display": "summarized"}
    assert call["output_config"] == {"effort": "low"}  # a quick chat answers fast
    assert call["cache_control"] == {"type": "ephemeral"}
    assert call["system"][0]["cache_control"] == {"type": "ephemeral", "ttl": "1h"}
    assert call["betas"] == [FALLBACK_BETA] and call["fallbacks"] == "default"
    names = [t["name"] for t in call["tools"]]
    assert names == ["get_time", "set_light", "web_search", "web_fetch"]
    assert call["tools"][0]["eager_input_streaming"] is True
    assert {t.get("type") for t in call["tools"][2:]} == {"web_search_20260209", "web_fetch_20260209"}
    user, system = call["messages"]
    assert user == {"role": "user", "content": [{"type": "text", "text": "good morning"}]}
    assert system == {"role": "system", "content": "time: 10:00, source: chat, room: kitchen"}
    assert "".join(e["delta"] for e in rec.of("brain.text")) == "Morning, the user."
    assert rec.of("brain.thinking")[0]["delta"] == "greet him"
    assert rec.of("brain.done")[0]["text"] == "Morning, the user."
    assert mem.episodes == [("s1", "user", "good morning"), ("s1", "assistant", "Morning, the user.")]
    assert b.usage_totals["input_tokens"] == 10 and b.current_turn("s1") == 1


async def test_system_prompt_is_stable_across_turns(settings, bus) -> None:  # type: ignore[no-untyped-def]
    client = FakeAnthropic([text_message("one"), text_message("two")])
    b = brain(settings, bus, client)
    await b.ask("a")
    await b.ask("b")
    first, second = client.stream_calls
    assert first["system"] == second["system"] and first["tools"] == second["tools"]
    assert second["messages"][:2] == first["messages"] + [{"role": "assistant", "content": [
        {"type": "text", "text": "one"}]}][:1] or second["messages"][0] == first["messages"][0]
    assert len(second["messages"]) == 3  # append-only history


async def test_test_sessions_never_enter_history(settings, bus, db) -> None:  # type: ignore[no-untyped-def]
    from basil.memory.store import MemoryStore
    from tests.conftest import FakeAnthropic, text_message

    store = MemoryStore(db)
    b = brain(settings, bus, FakeAnthropic([text_message("hi"), text_message("hello")]))
    b.memory = store
    await b.ask("probe", session="zz-test-latency")
    assert db.query("SELECT COUNT(*) AS n FROM episodes")[0]["n"] == 0
    await b.ask("real", session="console")
    assert db.query("SELECT COUNT(*) AS n FROM episodes")[0]["n"] == 2


def test_effort_choice(settings, bus) -> None:  # type: ignore[no-untyped-def]
    b = brain(settings, bus, FakeAnthropic())
    assert b.choose_effort("lights off", "voice") == "low"
    assert b.choose_effort("plan my week step by step", "chat") == "high"
    assert b.choose_effort("x" * 1300, "chat") == "high"
    assert b.choose_effort("what's the temperature", "chat") == "low"  # quick questions answer fast
    assert b.choose_effort("draft a reply to Dana about Thursday", "chat") == "medium"  # writing gets more thought
    assert b.choose_effort("y" * 500, "chat") == "medium"
    assert b.choose_effort("anything", "voice", override="max") == "max"


async def test_no_fallbacks_or_web_search(settings, bus) -> None:  # type: ignore[no-untyped-def]
    settings.fallbacks = "off"
    settings.web_search = False
    client = FakeAnthropic([text_message("ok")])
    await brain(settings, bus, client).ask("hi")
    call = client.stream_calls[0]
    assert "betas" not in call and "fallbacks" not in call
    assert [t["name"] for t in call["tools"]] == ["get_time", "set_light"]


async def test_parallel_tool_loop(settings, bus) -> None:  # type: ignore[no-untyped-def]
    reg = ToolRegistry()
    started: list[str] = []
    both = asyncio.Event()

    async def waiter(args, ctx):  # type: ignore[no-untyped-def]
        started.append(args["n"])
        if len(started) == 2:
            both.set()
        await asyncio.wait_for(both.wait(), 1.0)  # deadlocks if tools ran one at a time
        return f"done {args['n']}"

    reg.register(Tool("wait", "Wait", obj_schema({"n": {"type": "string"}}, ["n"]), waiter))
    rec = Recorder(bus, "brain.tool_*")
    client = FakeAnthropic([
        tool_message(("t1", "wait", {"n": "a"}), ("t2", "wait", {"n": "b"}), text="Checking both."),
        text_message(" Both done."),
    ])
    reply = await brain(settings, bus, client, reg).ask("do both")
    assert reply.text == "Checking both. Both done."
    assert [c["result"] for c in reply.tool_calls] == ["done a", "done b"]
    results = client.stream_calls[1]["messages"][-1]
    assert results["role"] == "user" and [b["tool_use_id"] for b in results["content"]] == ["t1", "t2"]
    assert {e["name"] for e in rec.of("brain.tool_start")} == {"wait"}
    assert len(rec.of("brain.tool_end")) == 2 and all(e["ok"] for e in rec.of("brain.tool_end"))
    assert rec.of("brain.tool_input")


async def test_tool_errors_and_context(settings, bus) -> None:  # type: ignore[no-untyped-def]
    client = FakeAnthropic([
        tool_message(("t1", "set_light", {"room": "kitchen"}), ("t2", "nope", {})),
        tool_message(("t3", "set_light", {"room": "kitchen", "on": True})),
        text_message("Kitchen's on."),
    ])
    reply = await brain(settings, bus, client).ask("kitchen on", source="voice", session="v")
    assert [c["ok"] for c in reply.tool_calls] == [False, False, True]
    assert '"source": "voice"' in reply.tool_calls[2]["result"] and '"turn": 1' in reply.tool_calls[2]["result"]
    errors = client.stream_calls[1]["messages"][-1]["content"]
    assert all(block["is_error"] for block in errors)
    assert client.stream_calls[0]["output_config"]["effort"] == "low"
    assert all("thinking" not in call for call in client.stream_calls)  # spoken turns skip thinking: faster first word


async def test_voice_after_a_typed_turn_carries_no_old_thinking(settings, bus) -> None:  # type: ignore[no-untyped-def]
    client = FakeAnthropic([text_message("Typed answer.", thinking="hmm"), text_message("Spoken answer.")])
    b = brain(settings, bus, client)
    await b.ask("first, typed", session="mixed", source="chat")
    await b.ask("then spoken", session="mixed", source="voice")
    assert "thinking" in client.stream_calls[0] and "thinking" not in client.stream_calls[1]
    assert not [b for m in client.stream_calls[1]["messages"] if isinstance(m["content"], list)
                for b in m["content"] if b.get("type") == "thinking"]  # the API refuses one whose context is gone


async def test_pause_turn_refusal_and_tool_limit(settings, bus, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    client = FakeAnthropic([text_message("Searching", stop_reason="pause_turn"), text_message("... found it.")])
    reply = await brain(settings, bus, client).ask("look it up")
    assert reply.text == "Searching... found it." and len(client.stream_calls) == 2
    assert client.stream_calls[1]["messages"][-1]["role"] == "assistant"

    refused = FakeAnthropic([{"content": [], "stop_reason": "refusal", "usage": {}}])
    b = brain(settings, bus, refused)
    r = await b.ask("something bad")
    assert r.text == "I can't help with that one." and r.stop_reason == "refusal"
    assert b.conversation("default").messages[-1]["content"][0]["text"] == "I can't help with that one."

    import basil.brain.engine as engine

    monkeypatch.setattr(engine, "MAX_TOOL_ROUNDS", 2)
    looping = FakeAnthropic([tool_message(("a", "get_time", {})), tool_message(("b", "get_time", {}))])
    limited = await brain(settings, bus, looping).ask("loop")
    assert limited.stop_reason == "tool_limit" and "too many tool steps" in limited.text


async def test_max_tokens_with_truncated_tool(settings, bus) -> None:  # type: ignore[no-untyped-def]
    cut = tool_message(("x", "set_light", {"room": "k"}), stop_reason="max_tokens")
    client = FakeAnthropic([cut, cut, text_message("Okay, smaller.")])
    reply = await brain(settings, bus, client).ask("go")
    assert reply.text == "Okay, smaller." and reply.tool_calls == []
    assert client.stream_calls[1]["max_tokens"] == settings.max_tokens * 2  # retried with more room
    assert len(client.stream_calls[0]["messages"]) == len(client.stream_calls[1]["messages"])  # nothing ran
    error = client.stream_calls[2]["messages"][-1]["content"][0]
    assert error["is_error"] and "cut off" in error["content"]


async def test_stream_retry_and_failure_rolls_back(settings, bus) -> None:  # type: ignore[no-untyped-def]
    rec = Recorder(bus, "brain.*")
    client = FakeAnthropic([ValueError("bad tool json"), text_message("Recovered.")])
    b = brain(settings, bus, client)
    assert (await b.ask("hi")).text == "Recovered."
    assert rec.of("brain.retry")[0]["attempt"] == 1

    broken = FakeAnthropic([ValueError("x"), ValueError("y"), ValueError("z")])
    b2 = brain(settings, bus, broken)
    with pytest.raises(RuntimeError, match="3 times"):
        await b2.ask("hi")
    assert b2.conversation("default").messages == []  # turn rolled back

    down = FakeAnthropic([ConnectionError("network")])
    b3 = brain(settings, bus, down)
    with pytest.raises(ConnectionError):
        await b3.ask("hi")
    assert rec.of("brain.error")[-1]["error"].startswith("ConnectionError")


async def test_system_message_downgrade(settings, bus) -> None:  # type: ignore[no-untyped-def]
    async def context(text: str, source: str, room: str | None) -> str:
        return "mode: home"

    client = FakeAnthropic([RuntimeError("messages: role 'system' is not supported"), text_message("ok")])
    b = brain(settings, bus, client, context_fn=context)
    assert (await b.ask("status?")).text == "ok"
    assert b.use_system_messages is False
    sent = client.stream_calls[1]["messages"]
    assert len(sent) == 1 and sent[0]["content"][0]["text"] == "<context>\nmode: home\n</context>"
    client.script.append(text_message("two"))
    await b.ask("again")
    assert client.stream_calls[2]["messages"][-1]["content"][0]["text"].startswith("<context>")


async def test_images_and_failing_context(settings, bus) -> None:  # type: ignore[no-untyped-def]
    async def context(text: str, source: str, room: str | None) -> str:
        raise RuntimeError("context down")

    client = FakeAnthropic([text_message("A cat.")])
    reply = await brain(settings, bus, client, context_fn=context).ask("what's this", images=[(b"\xff\xd8", "image/jpeg")])
    assert reply.text == "A cat."
    content = client.stream_calls[0]["messages"][0]["content"]
    assert content[0]["type"] == "image" and content[0]["source"]["data"] == "/9g="
    assert len(client.stream_calls[0]["messages"]) == 1  # no context message when context failed


async def test_compaction(settings, bus) -> None:  # type: ignore[no-untyped-def]
    settings.max_history_messages = 3
    rec = Recorder(bus, "brain.compacted")
    mem = FakeMemory()
    client = FakeAnthropic([tool_message(("t", "get_time", {})), text_message("It's ten."), text_message("Yep.")],
                           create_replies=["the user asked the time; it was ten."])
    b = brain(settings, bus, client, memory=mem)
    await b.ask("time?")
    assert len(b.conversation("default").messages) == 4
    await b.ask("thanks")
    call = client.create_calls[0]
    assert call["model"] == "claude-opus-5-5" and call["output_config"] == {"effort": "low"}
    assert "get_time" in call["messages"][0]["content"]
    sent = client.stream_calls[2]["messages"]
    assert "the user asked the time" in sent[0]["content"][0]["text"] and sent[2]["content"][-1]["text"] == "thanks"
    assert rec.of("brain.compacted")[0]["summary"] == "the user asked the time; it was ten."
    assert any(s["kind"] == "episode_summary" for s in mem.saved)

    settings.max_history_messages = 1
    failing = FakeAnthropic([text_message("a"), text_message("b")], create_replies=[RuntimeError("down")])
    b2 = brain(settings, bus, failing)
    await b2.ask("first")
    await b2.ask("second")
    assert "first" in b2.conversation("default").summary


async def test_compaction_never_retries(settings, bus) -> None:  # type: ignore[no-untyped-def]
    settings.max_history_messages = 1
    client = FakeAnthropic([text_message("a"), text_message("b")], create_replies=["short"])
    asked: list[dict[str, Any]] = []
    client.with_options = lambda **options: asked.append(options) or client  # type: ignore[attr-defined]
    b = brain(settings, bus, client)
    await b.ask("first")
    await b.ask("second")
    assert asked == [{"max_retries": 0}] and b.conversation("default").summary == "short"


async def test_sessions_reset_and_availability(settings, bus) -> None:  # type: ignore[no-untyped-def]
    b = brain(settings, bus, None)
    assert b.available is False
    b2 = brain(settings, bus, FakeAnthropic([text_message("a"), text_message("b")]))
    await b2.ask("x", session="one")
    await b2.ask("y", session="two")
    assert b2.current_turn("one") == 1 and b2.current_turn("two") == 1
    b2.reset("one")
    assert b2.current_turn("one") == 0


def test_dropping_history_keeps_turn_numbers_and_waits_for_a_running_turn() -> None:
    from types import SimpleNamespace

    from basil.brain.engine import Brain, Conversation

    idle = Conversation("hud", [{"role": "user", "content": "the gym floor"}], turn_id=3)
    other = Conversation("voice", [{"role": "user", "content": "hello"}], turn_id=1)
    busy = Conversation("cli", [{"role": "user", "content": "gym floor again"}], turn_id=2)
    busy.lock = SimpleNamespace(locked=lambda: True)  # type: ignore[assignment]
    brain = SimpleNamespace(conversations={"hud": idle, "voice": other, "cli": busy})
    Brain.drop_history(brain, "gym floor")  # type: ignore[arg-type]
    assert idle.messages == [] and idle.turn_id == 3 and other.messages
    assert busy.messages and busy.stale
