"""Model hot-swap (BACKLOG "Model hot-swap"): the local models Ollama has, a timed test run, and a switch only
after the test passes."""
from __future__ import annotations

from typing import Any

from aiohttp import web
from aiohttp.test_utils import TestServer

from basil.brain.local_engine import LocalEngine


class FakeOllama:
    """Ollama's own API: /api/tags and a non-streamed /api/generate with its timings."""

    def __init__(self, broken: set[str] | None = None) -> None:
        self.broken = broken or set()
        self.generated: list[dict[str, Any]] = []
        self.parameters: dict[str, str] = {}  # per model; unlisted ones were made with Basil's 16k
        app = web.Application()
        app.router.add_post("/api/show", self.show)
        app.router.add_get("/api/tags", self.tags)
        app.router.add_post("/api/generate", self.generate)
        self.server = TestServer(app)

    async def show(self, request: web.Request) -> web.Response:
        model = (await request.json())["model"]
        return web.json_response({"parameters": self.parameters.get(model, "num_ctx    16384\ntemperature 1")})

    async def tags(self, request: web.Request) -> web.Response:
        return web.json_response({"models": [
            {"name": "basil:latest", "size": 13_800_000_000, "details": {"parameter_size": "20.9B", "family": "gpt-oss"}},
            {"name": "gpt-oss:120b", "size": 65_000_000_000, "details": {"parameter_size": "116.8B", "family": "gpt-oss"}},
        ]})

    async def generate(self, request: web.Request) -> web.Response:
        body = await request.json()
        self.generated.append(body)
        if body["model"] in self.broken:
            return web.json_response({"error": "model requires more system memory (64 GiB) than is available"},
                                     status=500)
        return web.json_response({"response": "I'm Basil.  I help the user\nwith his day.", "load_duration": 2_500_000_000,
                                  "prompt_eval_count": 40, "prompt_eval_duration": 2_000_000_000,
                                  "eval_count": 48, "eval_duration": 12_000_000_000})

    async def __aenter__(self) -> "FakeOllama":
        await self.server.start_server()
        return self

    async def __aexit__(self, *exc: Any) -> None:
        await self.server.close()

    @property
    def url(self) -> str:
        return str(self.server.make_url("/v1"))


async def test_models_bench_and_switch(bus) -> None:  # type: ignore[no-untyped-def]
    async with FakeOllama() as fake:
        engine = LocalEngine(bus, None, fake.url, "basil", system_fn=lambda: "S")
        models = await engine.models()
        assert [m["name"] for m in models] == ["basil:latest", "gpt-oss:120b"]
        assert models[1] == {"name": "gpt-oss:120b", "gb": 65.0, "params": "116.8B", "family": "gpt-oss"}
        assert engine.is_current("basil:latest") and not engine.is_current("gpt-oss:120b")
        result = await engine.bench("gpt-oss:120b")
        assert result["load_s"] == 2.5 and result["read_tps"] == 20.0 and result["write_tps"] == 4.0
        assert result["sample"] == "I'm Basil. I help the user with his day."
        assert fake.generated[-1]["options"] == {"num_predict": 48} and fake.generated[-1]["stream"] is False
        engine.use("gpt-oss:120b")
        assert engine.model == "gpt-oss:120b" and engine.is_current("gpt-oss:120b")


async def test_a_model_that_fails_its_test_is_never_switched_to(settings, fake_client) -> None:  # type: ignore[no-untyped-def]
    from aiohttp.test_utils import TestClient

    from basil.app import BasilApp
    from basil.server import create_app

    async with FakeOllama(broken={"gpt-oss:120b"}) as fake:
        settings.local_llm_url, settings.local_llm_model = fake.url, "basil"
        app = BasilApp(settings, client=fake_client, background=False)
        client = TestClient(TestServer(create_app(app)))
        await client.start_server()
        try:
            listing = await (await client.get("/api/brain/local/models")).json()
            assert listing["current"] == "basil" and [m["current"] for m in listing["models"]] == [True, False]
            bad = await client.post("/api/brain/local/model", json={"model": "gpt-oss:120b"})
            assert bad.status == 502 and "failed its test run" in (await bad.json())["error"]
            assert app.local_mind.model == "basil"  # kept
            missing = await client.post("/api/brain/local/model", json={"model": "llama9:400b"})
            assert missing.status == 404
            fake.broken.clear()
            for short in ("temperature 1", "num_ctx 4096"):  # no num_ctx at all is Ollama's 4,096
                fake.parameters["gpt-oss:120b"] = short
                cut = await client.post("/api/brain/local/model", json={"model": "gpt-oss:120b"})
                assert cut.status == 409 and "4,096 tokens" in (await cut.json())["error"]
                assert app.local_mind.model == "basil"
            fake.parameters.clear()
            ok = await (await client.post("/api/brain/local/model", json={"model": "gpt-oss:120b"})).json()
            assert ok["current"] == "gpt-oss:120b" and ok["bench"]["write_tps"] == 4.0
            assert app.db.get_setting("brain.local_model") == "gpt-oss:120b"  # remembered across restarts
            listing = await (await client.get("/api/brain/local/models")).json()
            assert listing["bench"]["gpt-oss:120b"]["write_tps"] == 4.0
        finally:
            await client.close()
