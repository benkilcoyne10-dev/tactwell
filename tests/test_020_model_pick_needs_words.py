"""Picking a local model on Systems: a test run that writes tokens but no words is a failed run (BASIL issue 1,
Dec 13 review). The model is not switched to and the error says why."""
from __future__ import annotations

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from tests.test_model_hotswap import FakeOllama


class SilentOllama(FakeOllama):
    def __init__(self, reply: str) -> None:
        super().__init__()
        self.reply = reply

    async def generate(self, request: web.Request) -> web.Response:
        self.generated.append(await request.json())
        return web.json_response({"response": self.reply, "load_duration": 2_500_000_000,
                                  "prompt_eval_count": 40, "prompt_eval_duration": 2_000_000_000,
                                  "eval_count": 48, "eval_duration": 12_000_000_000})


@pytest.mark.parametrize("reply", ["", "   \n\t "])
async def test_a_test_run_with_no_words_keeps_the_old_model(settings, fake_client, reply) -> None:  # type: ignore[no-untyped-def]
    from basil.app import BasilApp
    from basil.server import create_app

    async with SilentOllama(reply) as fake:
        settings.local_llm_url, settings.local_llm_model = fake.url, "basil"
        app = BasilApp(settings, client=fake_client, background=False)
        client = TestClient(TestServer(create_app(app)))
        await client.start_server()
        try:
            got = await client.post("/api/brain/local/model", json={"model": "gpt-oss:120b"})
            assert got.status == 502 and "answered nothing" in (await got.json())["error"]
            assert app.local_mind.model == "basil"
            assert app.db.get_setting("brain.local_model", "") != "gpt-oss:120b"
        finally:
            await client.close()
