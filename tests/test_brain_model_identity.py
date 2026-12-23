"""Readiness and quality belong to one exact model: a look-alike name is not ready, and after a model switch the
choices stay and a local turn uses the new model."""
from __future__ import annotations

import asyncio
import contextlib
import json
from typing import Any

import aiohttp
import pytest
from aiohttp import web

from basil.brain.backup import BackupBrain, ClaudeUnavailable
from basil.brain.local_engine import NUM_CTX, LocalEngine
from basil.skills.registry import Tool, ToolContext, ToolRegistry, obj_schema
from tests.conftest import FakeAnthropic, text_message
from tests.test_backup_brain import fake_streamer
from tests.test_brain_choice_rules import _api
from tests.test_local_engine import FakeModelServer, make_brain, registry_with_calendar, tool_call, words


@pytest.mark.parametrize("with_backup", [False, True])
async def test_look_alike_model_is_not_ready_and_a_saved_local_choice_never_pays(settings, bus, with_backup) -> None:  # type: ignore[no-untyped-def]
    claude = FakeAnthropic(script=[text_message("Claude must not run.")], create_replies=[text_message("nor this")])
    async with FakeModelServer([words("x")], model="basil-preview") as fake:
        local = LocalEngine(bus, ToolRegistry(), fake.url, "basil", lambda: "S")
        assert await local.ready() is False
        b = make_brain(settings, bus, claude, local, "local")
        b.backup = BackupBrain(bus, streamer=fake_streamer("From the backup.")[0]) if with_backup else None
        if with_backup:
            assert (await b.ask("hi", session="s", source="chat")).engine == "backup"
        else:
            with pytest.raises(Exception):
                await b.ask("hi", session="s", source="chat")
        assert b.first_mind("chat", None, None) == "local"  # still the saved choice
    assert fake.requests == [] and claude.stream_calls == [] and claude.create_calls == []


async def test_readiness_gates_both_choices_then_each_saves_on_its_own(settings, clock) -> None:  # type: ignore[no-untyped-def]
    async with FakeModelServer([], model="basil-preview") as fake:
        basil, client = await _api(settings, clock, fake.url)
        try:
            state = await (await client.get("/api/brain")).json()
            assert state["local"]["ready"] is False  # the HUD disables both unpicked Local buttons on this
            fake.model = "basil"
            basil.local_mind._health = (0.0, False)  # the one-minute cache has expired
            assert (await (await client.get("/api/brain")).json())["local"]["ready"] is True
            for body, want in (({"mode": "local"}, ("local", "claude")), ({"background": "local"}, ("local", "local"))):
                assert (await client.post("/api/brain", json=body)).status == 200
                got = await (await client.get("/api/brain")).json()
                assert (got["mode"], got["background"]) == want
        finally:
            await client.close()
            await basil.stop()


async def test_after_a_model_switch_choices_stay_and_a_local_turn_uses_the_new_model(settings, clock) -> None:  # type: ignore[no-untyped-def]
    async with FakeModelServer([words("From B.")], model="model-b") as fake:
        basil, client = await _api(settings, clock, fake.url)
        try:
            (basil.settings.data_dir / "local_eval.json").write_text(json.dumps(
                {"ran": True, "model": "basil", "ready": True, "verdict": "ready", "at": "2026-12-01T02:00", "n": 10,
                 "passed": 9}), encoding="utf-8")
            assert (await client.post("/api/brain", json={"mode": "local", "background": "local"})).status == 200

            async def models() -> list[dict[str, Any]]:
                return [{"name": "model-b"}]

            async def context_length(model: str) -> int:
                return 100_000

            async def bench(model: str) -> dict[str, Any]:
                return {"model": model, "write_tps": 5.0, "sample": "Ready."}  # a run that wrote words (Dec 13 check)

            local = basil.local_mind
            local.models, local.context_length, local.bench = models, context_length, bench
            assert (await client.post("/api/brain/local/model", json={"model": "model-b"})).status == 200
            state = await (await client.get("/api/brain")).json()
            assert (state["mode"], state["background"], state["local"]["model"]) == ("local", "local", "model-b")
            assert (await (await client.get("/api/localeval")).json())["last"]["model"] == "basil"  # the HUD says so
            out = await (await client.post("/api/brain/try", json={"text": "hi", "engine": "local"})).json()
            assert out["engine"] == "local" and fake.requests[-1]["model"] == "model-b"
        finally:
            await client.close()
            await basil.stop()


async def test_a_switch_during_the_readiness_check_never_labels_it_with_the_old_model(settings, clock) -> None:  # type: ignore[no-untyped-def]
    async with FakeModelServer([], model="model-b") as fake:
        basil, client = await _api(settings, clock, fake.url)
        try:
            async def ready() -> bool:  # the switch lands while the model list is being read
                basil.local_mind.use("model-b")
                return True

            basil.local_mind.ready = ready
            local = (await (await client.get("/api/brain")).json())["local"]
            assert (local["model"], local["ready"]) == ("model-b", True)
        finally:
            await client.close()
            await basil.stop()


class _HeldExit:
    """A real session whose first exit (the readiness check's) waits, so a model switch can land in that gap."""

    def __init__(self, leaving: asyncio.Event, release: asyncio.Event) -> None:
        self.leaving, self.release = leaving, release
        self.session = aiohttp.ClientSession()

    async def __aenter__(self) -> aiohttp.ClientSession:
        return await self.session.__aenter__()

    async def __aexit__(self, *exc: Any) -> None:
        await self.session.__aexit__(*exc)
        if not self.leaving.is_set():
            self.leaving.set()
            await self.release.wait()


@pytest.mark.parametrize("listed,fallback", [("model-b", True), ("model-b", False), ("model-a", False)])
async def test_a_chat_turn_that_waited_across_a_model_switch_routes_on_the_new_model(settings, bus, listed, fallback) -> None:  # type: ignore[no-untyped-def]
    claude = FakeAnthropic(script=[text_message("Claude must not run.")], create_replies=[text_message("nor this")])
    leaving, release = asyncio.Event(), asyncio.Event()
    async with FakeModelServer([words("From this PC.")], model=listed) as fake:
        local = LocalEngine(bus, ToolRegistry(), fake.url, "model-a", lambda: "S",
                            session_factory=lambda: _HeldExit(leaving, release))
        b = make_brain(settings, bus, claude, local, "local")
        b.claude_fallback_fn = lambda: fallback
        turn = asyncio.create_task(b.ask("hi", session="s", source="chat"))
        await asyncio.wait_for(leaving.wait(), 10)
        local.use("model-b")
        release.set()
        if listed == "model-b":
            assert (await turn).engine == "local"
            assert [r["model"] for r in fake.requests] == ["model-b"]
        else:  # only the old model is there: nothing may answer as Local
            with pytest.raises(ClaudeUnavailable):
                await turn
            assert fake.requests == []
    assert claude.stream_calls == [] and claude.create_calls == []


class _SwitchesAwayAndBack:
    """The first session (the readiness check's): the model goes to B while the inventory is read, and back to A
    as the session closes. Later sessions are plain."""

    def __init__(self, engine: list[LocalEngine], used: list[bool]) -> None:
        self.engine, self.first = engine, not used
        used.append(True)
        self.session = aiohttp.ClientSession()

    async def __aenter__(self) -> Any:
        real = await self.session.__aenter__()
        return self if self.first else real

    async def __aexit__(self, *exc: Any) -> None:
        await self.session.__aexit__(*exc)
        if self.first:
            self.engine[0].use("model-a")

    @contextlib.asynccontextmanager
    async def get(self, url: str, **kw: Any) -> Any:
        async with self.session.get(url, **kw) as r:
            read = r.json

            async def json_then_switch(**k: Any) -> Any:
                data = await read(**k)
                self.engine[0].use("model-b")
                return data

            r.json = json_then_switch  # type: ignore[method-assign]
            yield r


async def test_a_switch_away_and_back_during_one_check_never_keeps_the_other_models_answer(settings, bus) -> None:  # type: ignore[no-untyped-def]
    claude = FakeAnthropic(script=[text_message("Claude must not run.")], create_replies=[text_message("nor this")])
    engine: list[LocalEngine] = []
    used: list[bool] = []
    async with FakeModelServer([words("From A.")], model="model-a") as fake:
        local = LocalEngine(bus, ToolRegistry(), fake.url, "model-a", lambda: "S",
                            session_factory=lambda: _SwitchesAwayAndBack(engine, used))
        engine.append(local)
        b = make_brain(settings, bus, claude, local, "local")
        b.claude_fallback_fn = lambda: True
        assert (await b.ask("hi", session="s", source="chat")).engine == "local"
        assert await local.ready() is True
        assert [r["model"] for r in fake.requests] == ["model-a"]
    assert claude.stream_calls == [] and claude.create_calls == []


class _TwoSizes(FakeModelServer):
    """model-a and model-b with their own context sizes. model-a's size answer waits for the test, and a small
    model refuses a request that carries tools."""

    def __init__(self, sizes: dict[str, int]) -> None:
        super().__init__([])
        self.sizes, self.asked, self.release = sizes, asyncio.Event(), asyncio.Event()
        self.on_first: Any = None  # run while the first chat request is being answered
        self.listed = list(sizes)  # the inventory
        self.inventories: list[list[str]] = []
        self.on_inventory: list[Any] = []  # one per inventory request, run while it is being answered
        self.server.app.router.add_post("/api/show", self.show)

    async def models(self, request: web.Request) -> web.Response:
        self.inventories.append(list(self.listed))
        if self.on_inventory:
            self.on_inventory.pop(0)()
        return web.json_response({"data": [{"id": m} for m in self.listed]})

    async def show(self, request: web.Request) -> web.Response:
        model = (await request.json())["model"]
        if model == "model-a":
            self.asked.set()
            await self.release.wait()
        return web.json_response({"parameters": f"num_ctx {self.sizes[model]}"})

    async def chat(self, request: web.Request) -> web.StreamResponse:
        body = await request.json()
        if self.on_first and not self.requests:
            self.on_first()
        if body["model"] not in self.listed:
            self.requests.append(body)
            return web.Response(status=404, text="model not found")
        if "tools" in body and self.sizes[body["model"]] < NUM_CTX:
            self.requests.append(body)
            return web.Response(status=500, text="prompt too large")
        return await super().chat(request)

    async def native_chat(self, request: web.Request) -> web.StreamResponse:
        """Ollama's own endpoint, which the local mind uses: the same hook and inventory check as chat()."""
        body = await request.json()
        if self.on_first and not self.requests:
            self.on_first()
        if body["model"] not in self.listed:
            self.requests.append(body)
            return web.json_response({"error": "model not found"}, status=404)
        return await super().native_chat(request)


@pytest.mark.parametrize("b_small,fallback", [(True, True), (True, False), (False, True)])
async def test_a_size_looked_up_for_the_old_model_is_never_applied_to_the_new_one(settings, bus, b_small, fallback) -> None:  # type: ignore[no-untyped-def]
    claude = FakeAnthropic(script=[text_message("Claude must not run.")], create_replies=[text_message("nor this")])
    sizes = {"model-a": 100_000 if b_small else 4096, "model-b": 4096 if b_small else 100_000}
    async with _TwoSizes(sizes) as fake:
        reg, _ = registry_with_calendar()
        local = LocalEngine(bus, reg, fake.url, "model-a", lambda: "S")
        b = make_brain(settings, bus, claude, local, "local")
        b.claude_fallback_fn = lambda: fallback
        turn = asyncio.create_task(b.ask("hi", session="s", source="chat"))
        await asyncio.wait_for(fake.asked.wait(), 10)
        local.use("model-b")
        fake.release.set()
        assert (await turn).engine == "local"
        assert (await b.ask("again", session="s", source="chat")).engine == "local"
        # the turn already under way keeps model-a (a switch waits for the next turn); each request carries its own
        # model's size: num_ctx at or above 100k only for the 100k model
        assert [(r["model"], r["options"]["num_ctx"] >= 100_000) for r in fake.requests] == [
            ("model-a", b_small), ("model-b", not b_small)]
    assert claude.stream_calls == [] and claude.create_calls == []



@pytest.mark.parametrize("fallback", [True, False])
async def test_a_switch_while_a_plain_turn_is_answered_waits_for_the_next_turn(settings, bus, fallback) -> None:  # type: ignore[no-untyped-def]
    # 0.2.0 has no small tier that reads facts first: the switch lands while model-a is answering instead
    claude = FakeAnthropic(script=[text_message("Claude must not run.")], create_replies=[text_message("nor this")])
    async with _TwoSizes({"model-a": 4096, "model-b": 100_000}) as fake:
        fake.release.set()
        reg, _ = registry_with_calendar()
        local = LocalEngine(bus, reg, fake.url, "model-a", lambda: "S")
        fake.on_first = lambda: local.use("model-b")
        b = make_brain(settings, bus, claude, local, "local")
        b.claude_fallback_fn = lambda: fallback
        assert (await b.ask("hi", session="s", source="chat")).engine == "local"
        assert [(r["model"], r["options"]["num_ctx"] >= 100_000) for r in fake.requests] == [("model-a", False)]
        assert (await b.ask("again", session="s", source="chat")).engine == "local"
        assert (fake.requests[-1]["model"], fake.requests[-1]["options"]["num_ctx"] >= 100_000) == ("model-b", True)
    assert claude.stream_calls == [] and claude.create_calls == []


@pytest.mark.parametrize("ran,fallback", [(True, True), (True, False), (False, True), (False, False)])
async def test_a_switch_between_tool_rounds_waits_for_the_next_turn(settings, bus, ran, fallback) -> None:  # type: ignore[no-untyped-def]
    claude = FakeAnthropic(script=[text_message("Claude must not run.")], create_replies=[text_message("nor this")])
    async with _TwoSizes({"model-a": 100_000, "model-b": 4096}) as fake:
        fake.release.set()
        reg = ToolRegistry()
        local = LocalEngine(bus, reg, fake.url, "model-a", lambda: "S")

        async def calendar(a: dict[str, Any], c: ToolContext) -> Any:
            local.use("model-b")
            return {"events": []}

        reg.register(Tool("calendar_events", "Read calendar events.", obj_schema(), calendar))
        call = tool_call("calendar_events", {})
        if not ran:  # unreadable arguments: nothing runs, so a failure here may be retried on another mind
            call = [{"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "c1", "function": {
                "name": "calendar_events", "arguments": "{"}}]}}]}]
            fake.on_first = lambda: local.use("model-b")
        fake.replies = [call, words("Nothing today.")]
        b = make_brain(settings, bus, claude, local, "local")
        b.claude_fallback_fn = lambda: fallback
        reply = await b.ask("when?", session="s", source="chat")
        assert (reply.engine, reply.text) == ("local", "Nothing today.")
        assert [(r["model"], r["options"]["num_ctx"] >= 100_000) for r in fake.requests] == [("model-a", True)] * 2
        assert (await b.ask("again", session="s", source="chat")).engine == "local"
        assert (fake.requests[-1]["model"], fake.requests[-1]["options"]["num_ctx"] >= 100_000) == ("model-b", False)
    assert claude.stream_calls == [] and claude.create_calls == []


@pytest.mark.parametrize("listed,fallback", [(True, True), (True, False), (False, True), (False, False)])
async def test_a_turn_never_pins_a_model_that_has_not_passed_its_own_readiness_check(settings, bus, listed, fallback) -> None:  # type: ignore[no-untyped-def]
    claude = FakeAnthropic(script=[text_message("From Claude.")], create_replies=[text_message("nor this")])
    async with _TwoSizes({"model-a": 100_000, "model-b": 100_000}) as fake:
        if not listed:
            fake.listed = ["model-a"]
        local = LocalEngine(bus, ToolRegistry(), fake.url, "model-a", lambda: "S")
        b = make_brain(settings, bus, claude, local, "local")
        b.claude_fallback_fn = lambda: fallback
        turn = asyncio.create_task(b.ask("hi", session="s", source="chat"))
        await asyncio.wait_for(fake.asked.wait(), 10)  # model-a passed ready(); its size is being looked up
        local.use("model-b")
        fake.release.set()
        # 0.2.0 pins the turn's model when it starts: model-a, which passed its own check, answers this turn
        assert (await turn).engine == "local"
        assert len(fake.inventories) == 1 and [r["model"] for r in fake.requests] == ["model-a"]
        # the next turn checks model-b itself before anything is sent to it
        if listed:
            assert (await b.ask("again", session="s", source="chat")).engine == "local"
        elif fallback:  # not ready: the normal rules, so the allowed fallback answers
            assert (await b.ask("again", session="s", source="chat")).engine == "claude"
        else:
            with pytest.raises(ClaudeUnavailable):
                await b.ask("again", session="s", source="chat")
        assert len(fake.inventories) == 2  # model-b's own check
        assert [r["model"] for r in fake.requests] == ["model-a"] + (["model-b"] if listed else [])
    assert len(claude.stream_calls) == (1 if fallback and not listed else 0) and claude.create_calls == []


@pytest.mark.parametrize("fallback", [True, False])
async def test_two_switches_during_one_check_still_find_the_current_model_ready(settings, bus, fallback) -> None:  # type: ignore[no-untyped-def]
    claude = FakeAnthropic(script=[text_message("Claude must not run.")], create_replies=[text_message("nor this")])
    async with _TwoSizes({"model-a": 100_000, "model-b": 100_000, "model-c": 100_000}) as fake:
        fake.release.set()
        local = LocalEngine(bus, ToolRegistry(), fake.url, "model-a", lambda: "S")
        fake.on_inventory = [lambda: local.use("model-b"), lambda: local.use("model-c")]
        b = make_brain(settings, bus, claude, local, "local")
        b.claude_fallback_fn = lambda: fallback
        assert (await b.ask("hi", session="s", source="chat")).engine == "local"
        assert [r["model"] for r in fake.requests] == ["model-c"]

        local.use("model-a")
        fake.on_inventory = [lambda: local.use("model-b"), lambda: local.use("model-c")]
        assert await local.ready() is True  # judged for model-c, the one selected now
        checks = len(fake.inventories)
        assert await local.ready() is True and len(fake.inventories) == checks + 1  # the moved answer wasn't cached
    assert claude.stream_calls == [] and claude.create_calls == []


@pytest.mark.parametrize("with_backup", [False, True])
async def test_conversation_local_background_claude_with_only_another_model_listed_never_pays(
        settings, clock, with_backup) -> None:  # type: ignore[no-untyped-def]
    claude = FakeAnthropic(script=[text_message("Claude must not run.")], create_replies=[text_message("nor this")])
    quality = {"ran": True, "model": "basil", "ready": True, "verdict": "ready", "at": "2026-12-01T02:00", "n": 10,
               "passed": 9}
    async with FakeModelServer([], model="some-other-model") as fake:
        basil, client = await _api(settings, clock, fake.url)
        try:
            (basil.settings.data_dir / "local_eval.json").write_text(json.dumps(quality), encoding="utf-8")
            # saved directly: the panel only offers Local while it is ready, so this is a choice made before it went away
            basil.db.set_setting("brain.mode", "local")
            basil.db.set_setting("brain.background", "claude")
            basil.brain._client, basil.brain._given = claude, True
            basil.brain.backup = BackupBrain(basil.bus, streamer=fake_streamer("From the backup.")[0]) if with_backup else None
            done: list[dict[str, Any]] = []
            errors: list[dict[str, Any]] = []
            basil.bus.subscribe("brain.done", lambda e: done.append(e.data))
            basil.bus.subscribe("brain.error", lambda e: errors.append(e.data))
            state = await (await client.get("/api/brain")).json()
            assert (state["mode"], state["background"], state["claude_fallback"]) == ("local", "claude", False)
            assert state["local"]["ready"] is False
            if with_backup:
                assert (await basil.brain.ask("hi", session="s", source="chat")).engine == "backup"
                assert [d["engine"] for d in done] == ["backup"] and not errors
            else:
                with pytest.raises(ClaudeUnavailable):
                    await basil.brain.ask("hi", session="s", source="chat")
                assert errors and not done
            after = await (await client.get("/api/brain")).json()
            assert (after["mode"], after["background"], after["claude_fallback"]) == ("local", "claude", False)
            assert (await (await client.get("/api/localeval")).json())["last"] == quality
        finally:
            await client.close()
            await basil.stop()
    assert fake.requests == [] and claude.stream_calls == [] and claude.create_calls == []
