"""Basil's local mind: an OpenAI-compatible model server with the same tools, gates and history as Claude."""
from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from typing import Any

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from basil.brain import local_engine
from basil.brain.engine import Brain, Conversation
from basil.brain.local_engine import LocalEngine, to_openai, tools_for
from basil.skills.registry import Tool, ToolContext, ToolRegistry, obj_schema
from tests.conftest import FakeAnthropic, text_message, tool_message


def sse(*chunks: dict[str, Any]) -> bytes:
    return b"".join(b"data: " + json.dumps(c).encode() + b"\n\n" for c in chunks) + b"data: [DONE]\n\n"


def words(text: str) -> list[dict[str, Any]]:
    parts = text.split()
    return [{"choices": [{"delta": {"content": w + (" " if i < len(parts) - 1 else "")}}]} for i, w in enumerate(parts)]


def tool_call(name: str, args: dict[str, Any], cid: str = "call_1") -> list[dict[str, Any]]:
    raw = json.dumps(args)
    return [{"choices": [{"delta": {"tool_calls": [{"index": 0, "id": cid, "type": "function",
                                                    "function": {"name": name, "arguments": raw[:5]}}]}}]},
            {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": raw[5:]}}]}}]}]


class FakeModelServer:
    """Answers /v1/models and streams scripted /v1/chat/completions replies, recording each request."""

    def __init__(self, replies: list[Any], model: str = "gpt-oss:20b") -> None:
        self.replies = list(replies)
        self.requests: list[dict[str, Any]] = []
        self.model = model
        app = web.Application()
        app.router.add_get("/v1/models", self.models)
        app.router.add_post("/v1/chat/completions", self.chat)
        self.server = TestServer(app)

    async def models(self, request: web.Request) -> web.Response:
        return web.json_response({"data": [{"id": self.model}]})

    async def chat(self, request: web.Request) -> web.StreamResponse:
        self.requests.append(await request.json())
        reply = self.replies.pop(0) if self.replies else words("Okay.")
        if reply == 500:
            return web.Response(status=500, text="model crashed")
        resp = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await resp.prepare(request)
        await resp.write(sse(*reply))
        return resp

    async def __aenter__(self) -> "FakeModelServer":
        await self.server.start_server()
        return self

    async def __aexit__(self, *exc: Any) -> None:
        await self.server.close()

    @property
    def url(self) -> str:
        return str(self.server.make_url("/v1"))


def registry_with_calendar() -> tuple[ToolRegistry, list[Any]]:
    reg, calls = ToolRegistry(), []

    async def calendar(a: dict[str, Any], c: ToolContext) -> Any:
        calls.append((a, c.source))
        return {"events": [{"title": "AA 4482 to Chicago", "start": "17:33"}]}

    reg.register(Tool("calendar_events", "Read calendar events.", obj_schema({"offset_days": {"type": "integer"}}),
                      calendar, category="google"))
    reg.register(Tool("unlisted_tool", "Not on the local toolbelt.", obj_schema(), calendar))
    return reg, calls


def test_the_history_converts_both_ways() -> None:
    msgs = [{"role": "user", "content": [{"type": "text", "text": "When do I fly?"}]},
            {"role": "system", "content": "now: Friday 3 PM"},
            {"role": "assistant", "content": [{"type": "thinking", "thinking": "private"},
                                              {"type": "text", "text": "Checking."},
                                              {"type": "tool_use", "id": "t1", "name": "calendar_events",
                                               "input": {"offset_days": 0}}]},
            {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1", "content": "{\"events\": []}"}]}]
    out = to_openai("SYSTEM", msgs)
    assert out[0] == {"role": "system", "content": "SYSTEM"}
    assert out[1] == {"role": "user", "content": "When do I fly?"}
    assert out[2]["role"] == "user" and "now: Friday 3 PM" in out[2]["content"]  # live context as a note
    assert out[3]["content"] == "Checking." and "private" not in json.dumps(out)  # thinking stays private
    assert out[3]["tool_calls"][0]["function"] == {"name": "calendar_events", "arguments": "{\"offset_days\": 0}"}
    assert out[4] == {"role": "tool", "tool_call_id": "t1", "content": "{\"events\": []}"}


def test_the_local_toolbelt_is_trimmed() -> None:
    reg, _ = registry_with_calendar()
    assert [t["function"]["name"] for t in tools_for(reg)] == ["calendar_events"]  # never the whole registry


async def test_a_turn_with_a_tool_round_trip(bus, recorder) -> None:  # type: ignore[no-untyped-def]
    reg, calls = registry_with_calendar()
    async with FakeModelServer([tool_call("calendar_events", {"offset_days": 0}),
                                words("You fly at 5:33 PM.")]) as fake:
        engine = LocalEngine(bus, reg, fake.url, "gpt-oss:20b", system_fn=lambda: "You are Basil.")
        assert await engine.ready()
        convo = Conversation("phone", messages=[{"role": "user", "content": [{"type": "text", "text": "When?"}]}])
        out = await engine.turn(convo, ToolContext(session="phone", source="voice", user_text="When?"))
    assert out["text"] == "You fly at 5:33 PM."
    assert calls == [({"offset_days": 0}, "voice")]  # the same gates: the tool ran as the user's own voice turn
    assert [m["role"] for m in convo.messages] == ["user", "assistant", "user", "assistant"]
    assert convo.messages[1]["content"][0] == {"type": "tool_use", "id": "call_1", "name": "calendar_events",
                                               "input": {"offset_days": 0}}
    assert convo.messages[2]["content"][0]["type"] == "tool_result"
    assert "".join(e["delta"] for e in recorder.of("brain.text")) == "You fly at 5:33 PM."
    sent = fake.requests[0]
    assert sent["model"] == "gpt-oss:20b" and sent["stream"] is True
    assert [t["function"]["name"] for t in sent["tools"]] == ["calendar_events"]


def make_brain(settings, bus, client: Any, engine: LocalEngine | None, mode: str) -> Brain:  # type: ignore[no-untyped-def]
    b = Brain(settings, ToolRegistry(), bus, client=client)
    b.local = engine
    b.mode_fn = lambda: mode
    return b


async def test_local_first_answers_without_claude(settings, bus) -> None:  # type: ignore[no-untyped-def]
    claude = FakeAnthropic(script=[text_message("Claude here.")])
    async with FakeModelServer([words("Local here.")]) as fake:
        b = make_brain(settings, bus, claude, LocalEngine(bus, ToolRegistry(), fake.url, "gpt-oss:20b", lambda: "S"),
                       "local")
        logged: list[dict[str, Any]] = []
        b.memory = SimpleNamespace(log_episode=lambda s, role, text, meta: logged.append(meta))
        reply = await b.ask("hi", session="s", source="chat")
    assert logged[-1]["engine"] == "local"  # the quality gate skips this reply
    assert reply.text == "Local here." and reply.engine == "local" and reply.to_dict()["engine"] == "local"
    assert claude.stream_calls == []


async def test_a_failing_local_model_falls_back_to_claude(settings, bus) -> None:  # type: ignore[no-untyped-def]
    claude = FakeAnthropic(script=[text_message("Claude here.")])
    async with FakeModelServer([500]) as fake:
        b = make_brain(settings, bus, claude, LocalEngine(bus, ToolRegistry(), fake.url, "gpt-oss:20b", lambda: "S"),
                       "local")
        b.claude_fallback_fn = lambda: True  # The user allows a paid fallback here
        reply = await b.ask("hi", session="s", source="chat")
    assert reply.text == "Claude here." and reply.engine == "claude"
    roles = [m["role"] for m in b.conversation("s").messages if m["role"] != "system"]
    assert roles == ["user", "assistant"]  # the failed local attempt left nothing behind


async def test_claude_unreachable_the_local_model_answers(settings, bus) -> None:  # type: ignore[no-untyped-def]
    class APIConnectionError(Exception):
        pass

    claude = FakeAnthropic(script=[APIConnectionError("no route")])
    async with FakeModelServer([words("Local here.")]) as fake:
        b = make_brain(settings, bus, claude, LocalEngine(bus, ToolRegistry(), fake.url, "gpt-oss:20b", lambda: "S"),
                       "claude")
        reply = await b.ask("hi", session="s", source="chat")
    assert reply.text == "Local here." and reply.engine == "local"


async def test_photos_go_to_claude_even_local_first(settings, bus) -> None:  # type: ignore[no-untyped-def]
    claude = FakeAnthropic(script=[text_message("I see a porch.")])
    async with FakeModelServer([words("Local here.")]) as fake:
        b = make_brain(settings, bus, claude, LocalEngine(bus, ToolRegistry(), fake.url, "gpt-oss:20b", lambda: "S"),
                       "local")
        reply = await b.ask("what's this?", session="s", source="chat", images=[(b"\xff\xd8jpeg", "image/jpeg")])
    assert reply.text == "I see a porch." and fake.requests == []


async def test_not_running_means_not_ready(bus) -> None:  # type: ignore[no-untyped-def]
    engine = LocalEngine(bus, ToolRegistry(), "http://127.0.0.1:9/v1", "gpt-oss:20b", lambda: "S")
    assert await engine.ready() is False and engine.error
    assert await LocalEngine(bus, ToolRegistry(), "", "", lambda: "S").ready() is False


async def test_the_app_reports_and_switches_its_minds(settings, clock) -> None:  # type: ignore[no-untyped-def]
    import dataclasses

    from aiohttp.test_utils import TestClient

    from basil.app import BasilApp
    from basil.server import create_app

    s = dataclasses.replace(settings, local_llm_url="http://127.0.0.1:9/v1", local_llm_model="gpt-oss:20b")
    basil = BasilApp(s, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    client = TestClient(TestServer(create_app(basil)))
    await client.start_server()
    try:
        data = await (await client.get("/api/brain")).json()
        assert data["mode"] == "claude" and data["local"]["model"] == "gpt-oss:20b" and data["local"]["ready"] is False
        assert basil.brain.local is basil.local_mind and basil.local_mind is not basil.local_brain  # not the labeler
        assert (await client.post("/api/brain", json={"mode": "local"})).status == 200
        assert (await (await client.get("/api/brain")).json())["mode"] == "local"
        assert (await client.post("/api/brain", json={"mode": "gpt"})).status == 400
        assert (await client.get("/api/brain/local")).status == 200  # the labeler's own status still answers
    finally:
        await client.close()
        await basil.stop()


async def test_try_a_mind_without_changing_owners_choice(settings, clock) -> None:  # type: ignore[no-untyped-def]
    import dataclasses

    from aiohttp.test_utils import TestClient

    from basil.app import BasilApp
    from basil.server import create_app

    async with FakeModelServer([words("Local here.")]) as fake:
        s = dataclasses.replace(settings, local_llm_url=fake.url, local_llm_model="gpt-oss:20b")
        basil = BasilApp(s, FakeAnthropic(), clock=clock, background=False, mcp_config={})
        await basil.start()
        client = TestClient(TestServer(create_app(basil)))
        await client.start_server()
        try:
            out = await (await client.post("/api/brain/try", json={"text": "hi", "engine": "local"})).json()
            assert out["engine"] == "local" and out["asked"] == "local" and out["text"] == "Local here."
            assert out["ms"] >= 0 and out["tools"] == []
            assert (await (await client.get("/api/brain")).json())["mode"] == "claude"  # his choice is untouched
            logged = basil.db.query("SELECT COUNT(*) AS n FROM episodes WHERE session=?", ("zz-test-brain-try",))
            assert logged[0]["n"] == 0  # test turns stay out of his history
            assert (await client.post("/api/brain/try", json={"text": "", "engine": "local"})).status == 400
            assert (await client.post("/api/brain/try", json={"text": "hi", "engine": "gpt"})).status == 400
        finally:
            await client.close()
            await basil.stop()


async def test_a_mind_lost_after_a_tool_ran_is_not_replayed_by_the_other(settings, bus) -> None:  # type: ignore[no-untyped-def]
    class APIConnectionError(Exception):
        pass

    reg, calls = registry_with_calendar()
    claude = FakeAnthropic(script=[tool_message(("toolu_1", "add_task", {})),
                                   APIConnectionError("dropped")])
    async with FakeModelServer([tool_call("calendar_events", {"offset_days": 0}), words("Done.")]) as fake:
        reg.register(Tool("add_task", "Add a task.", obj_schema(), reg.get("calendar_events").handler))
        b = Brain(settings, reg, bus, client=claude)
        b.local = LocalEngine(bus, reg, fake.url, "gpt-oss:20b", lambda: "S")
        b.mode_fn = lambda: "claude"
        reply = await b.ask("when?", session="s", source="chat")
    assert len(calls) == 1 and fake.requests == []
    assert reply.stop_reason == "interrupted" and "add task" in reply.text
    roles = [m["role"] for m in b.conversation("s").messages if m["role"] != "system"]
    assert roles == ["user", "assistant", "user", "assistant"]


async def test_a_mind_lost_after_only_a_lookup_still_falls_back(settings, bus) -> None:  # type: ignore[no-untyped-def]
    class APIConnectionError(Exception):
        pass

    reg, calls = registry_with_calendar()
    claude = FakeAnthropic(script=[tool_message(("toolu_1", "calendar_events", {"offset_days": 0})),
                                   APIConnectionError("dropped")])
    async with FakeModelServer([words("Local here.")]) as fake:
        b = Brain(settings, reg, bus, client=claude)
        b.local = LocalEngine(bus, reg, fake.url, "gpt-oss:20b", lambda: "S")
        b.mode_fn = lambda: "claude"
        reply = await b.ask("when?", session="s", source="chat")
    assert reply.engine == "local" and reply.text == "Local here."

async def test_an_empty_local_answer_leaves_no_empty_block(bus) -> None:  # type: ignore[no-untyped-def]
    async with FakeModelServer([words("")]) as fake:
        engine = LocalEngine(bus, ToolRegistry(), fake.url, "gpt-oss:20b", system_fn=lambda: "S")
        convo = Conversation("s", messages=[{"role": "user", "content": [{"type": "text", "text": "hi"}]}])
        await engine.turn(convo, ToolContext(session="s", source="chat", user_text="hi"))
    assert convo.messages[-1]["content"] == [{"type": "text", "text": "(no answer)"}]


async def test_a_cut_off_job_is_not_accepted_as_finished(bus) -> None:  # type: ignore[no-untyped-def]
    class _Cut(FakeModelServer):
        async def chat(self, request: web.Request) -> web.StreamResponse:
            return web.json_response({"choices": [{"message": {"content": "Half a dr"}, "finish_reason": "length"}]})

    async with _Cut([]) as fake:
        engine = LocalEngine(bus, ToolRegistry(), fake.url, "gpt-oss:20b", system_fn=lambda: "S")
        with pytest.raises(RuntimeError, match="cut off"):
            await engine.complete("S", "zz-test", 5)


async def test_a_leaked_channel_marker_never_enters_the_history(bus) -> None:  # type: ignore[no-untyped-def]
    async with FakeModelServer([tool_call("calendar_events<|channel|>commentary", {}), words("Done.")]) as fake:
        reg, calls = registry_with_calendar()
        engine = LocalEngine(bus, reg, fake.url, "gpt-oss:20b", system_fn=lambda: "S")
        convo = Conversation("s", messages=[{"role": "user", "content": [{"type": "text", "text": "when?"}]}])
        await engine.turn(convo, ToolContext(session="s", source="chat", user_text="when?"))
    assert convo.messages[1]["content"][0]["name"] == "calendar_events" and len(calls) == 1


def test_a_long_context_note_never_trims_owners_question_away() -> None:
    from basil.brain.local_engine import fit_messages, to_openai

    msgs = [{"role": "user", "content": [{"type": "text", "text": "zz-test old " * 400}]},
            {"role": "assistant", "content": [{"type": "text", "text": "old answer"}]},
            {"role": "user", "content": [{"type": "text", "text": "When do I fly?"}]},
            {"role": "system", "content": "zz-test context " * 900}]
    out = fit_messages(to_openai("S", msgs), [], num_ctx=2000, reserve=100)
    assert out[1]["content"] == "When do I fly?" and out[2]["content"].startswith("<context>")


async def test_a_turn_is_cut_on_silence_not_on_length(bus) -> None:  # type: ignore[no-untyped-def]
    class _Slow(FakeModelServer):
        gap = 0.1

        async def chat(self, request: web.Request) -> web.StreamResponse:
            resp = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
            await resp.prepare(request)
            for chunk in words("a b c d e f g h i j k l"):
                await asyncio.sleep(self.gap)
                await resp.write(b"data: " + json.dumps(chunk).encode() + b"\n\n")
            return resp

    async with _Slow([]) as fake:
        engine = LocalEngine(bus, ToolRegistry(), fake.url, "gpt-oss:20b", system_fn=lambda: "S", stall_s=1.0)
        text, _ = await engine._stream([], [], "s")
        assert text.endswith("k l")  # 1.2 s in all, past the 1 s silence limit
        fake.gap, engine.stall_s = 1.0, 0.2
        with pytest.raises(asyncio.TimeoutError):
            await engine._stream([], [], "s")


async def test_a_background_draft_may_outlast_the_silence_limit(bus, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    class _Draft(FakeModelServer):
        async def chat(self, request: web.Request) -> web.Response:
            await asyncio.sleep(0.4)
            return web.json_response({"choices": [{"message": {"content": "Draft."}, "finish_reason": "stop"}]})

    async with _Draft([]) as fake:
        engine = LocalEngine(bus, ToolRegistry(), fake.url, "gpt-oss:20b", system_fn=lambda: "S", stall_s=0.1)
        assert await engine.complete("S", "zz-test") == "Draft."
        monkeypatch.setattr(local_engine, "JOB_TOTAL_S", 0.1)
        with pytest.raises(asyncio.TimeoutError):
            await engine.complete("S", "zz-test")

