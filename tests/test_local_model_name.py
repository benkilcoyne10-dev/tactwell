"""The app's local model is "tactwell" (up to 0.1.3 the installer named its copy of llama3.2 "basil"). An update finds
only the old copy: it gets the new name too, and a user's own model of the old name is never picked up."""
from __future__ import annotations

from typing import Any

from aiohttp import web
from aiohttp.test_utils import TestServer

from basil.brain.local_engine import APP_MODEL, LocalEngine
from basil.config import Settings
from basil.skills.registry import ToolRegistry

LLAMA = {"digest": "aaa", "details": {"family": "llama", "parameter_size": "3.2B"}}
GPT_OSS = {"digest": "bbb", "details": {"family": "gptoss", "parameter_size": "20.9B"}}


class FakeOllama:
    def __init__(self, models: dict[str, dict[str, Any]]) -> None:
        self.models = dict(models)
        self.copies: list[dict[str, Any]] = []
        app = web.Application()
        app.router.add_get("/v1/models", lambda r: web.json_response({"data": [{"id": n} for n in self.models]}))
        app.router.add_get("/api/tags", lambda r: web.json_response(
            {"models": [{"name": n, **m} for n, m in self.models.items()]}))
        app.router.add_post("/api/copy", self.copy)
        self.server = TestServer(app)

    async def copy(self, request: web.Request) -> web.Response:
        body = await request.json()
        self.copies.append(body)
        self.models[f"{body['destination']}:latest"] = self.models[body["source"]]
        return web.Response()

    async def __aenter__(self) -> "FakeOllama":
        await self.server.start_server()
        return self

    async def __aexit__(self, *exc: Any) -> None:
        await self.server.close()


async def ready(models: dict[str, dict[str, Any]], bus: Any, model: str = APP_MODEL) -> tuple[bool, FakeOllama]:
    async with FakeOllama(models) as fake:
        engine = LocalEngine(bus, ToolRegistry(), str(fake.server.make_url("/v1")), model, lambda: "S")
        ok = await engine.ready()
        engine._health = (0.0, False)
        assert await engine.ready() is ok  # tried once per run, then only listed
        return ok, fake


def test_the_default_name_matches_the_installers() -> None:
    assert Settings.from_env({}).local_llm_model == APP_MODEL == "tactwell"


async def test_the_old_copy_of_llama_gets_the_new_name(bus) -> None:  # type: ignore[no-untyped-def]
    ok, fake = await ready({"llama3.2:latest": LLAMA, "basil:latest": LLAMA}, bus)
    assert ok and fake.copies == [{"source": "basil:latest", "destination": "tactwell"}]
    assert "basil:latest" in fake.models  # nothing deleted


async def test_without_the_stock_model_nothing_proves_it_is_the_installers_copy(bus) -> None:  # type: ignore[no-untyped-def]
    # a llama of 3.2B is also every fine-tune of llama3.2 a user names "basil"; only the stock digest proves the copy
    ok, fake = await ready({"basil:latest": LLAMA}, bus)
    assert not ok and fake.copies == []


async def test_a_users_own_model_of_the_old_name_is_left_alone(bus) -> None:  # type: ignore[no-untyped-def]
    ok, fake = await ready({"basil:latest": GPT_OSS}, bus)
    assert not ok and fake.copies == []
    tweaked = {**LLAMA, "digest": "ccc"}  # a llama 3.2 the user made their own (another digest than the stock one)
    ok, fake = await ready({"llama3.2:latest": LLAMA, "basil:latest": tweaked}, bus)
    assert not ok and fake.copies == []


async def test_nothing_is_named_when_the_app_model_is_there_or_another_is_set(bus) -> None:  # type: ignore[no-untyped-def]
    ok, fake = await ready({"tactwell:latest": LLAMA, "basil:latest": LLAMA}, bus)
    assert ok and fake.copies == []
    ok, fake = await ready({"llama3.2:latest": LLAMA, "basil:latest": LLAMA}, bus, model="gpt-oss:20b")
    assert not ok and fake.copies == []
