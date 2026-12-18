"""The cloud voice is warmed after a quiet spell, so the first sentence doesn't wait for it to load."""
from __future__ import annotations

from aiohttp import web
from aiohttp.test_utils import TestServer

from basil.voice.tts import ElevenLabsTTS, SpeechEngine


async def test_warm_up_calls_once_after_quiet_never_offline_and_never_raises() -> None:
    said: list[str] = []
    status = 200

    async def handler(request: web.Request) -> web.Response:
        said.append((await request.json())["text"])
        return web.Response(status=status, body=b"\x01\x00" * 10, content_type="audio/pcm")

    app = web.Application()
    app.router.add_post("/v1/text-to-speech/{voice}/stream", handler)
    server = TestServer(app)
    await server.start_server()
    tts = ElevenLabsTTS("k", "v", url=f"http://{server.host}:{server.port}/v1/text-to-speech/{{voice}}/stream")
    engine = SpeechEngine(tts)
    try:
        engine.offline_fn = lambda: True
        await engine.warm_up()
        assert said == []
        engine.offline_fn = None
        await engine.warm_up()
        await engine.warm_up()  # just used: no second call
        assert said == ["Hm."]
        await tts.synthesize("Hello.")
        assert await tts.warm_up() is False  # a real line counts as use too
        tts._called -= tts.QUIET_S + 1
        status = 500
        assert await tts.warm_up() is True  # refused, and nothing raised
        assert said == ["Hm.", "Hello.", "Hm."]
    finally:
        await tts._http().close()
        await server.close()


async def test_a_local_voice_has_nothing_to_warm() -> None:
    await SpeechEngine(object()).warm_up()
