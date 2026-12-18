"""A dead network costs one timeout, not one before every sentence: the local voice takes over for a minute."""
import aiohttp

from basil.voice.tts import SpeechEngine


class _Voice:
    def __init__(self, name, cloud=False, error=None):
        self.name, self.cloud, self.error, self.calls = name, cloud, error, 0

    async def synthesize(self, text):
        self.calls += 1
        if self.error:
            raise self.error
        return b"RIFFaudio", "audio/wav"


async def test_a_timeout_or_dropped_connection_rests_the_cloud_voice():
    for error in (TimeoutError(), aiohttp.ClientConnectionError("down")):
        cloud, local = _Voice("elevenlabs", cloud=True, error=error), _Voice("kokoro")
        engine = SpeechEngine(cloud, local)
        await engine.render("The first sentence.")
        await engine.render("The second sentence.")
        assert cloud.calls == 1 and local.calls == 2
        cloud.error, engine._net_down_until = None, 0.0  # the minute is over
        await engine.render("The third sentence.")
        assert cloud.calls == 2 and local.calls == 2


async def test_a_refusal_from_the_service_does_not_rest_it():
    cloud = _Voice("elevenlabs", cloud=True, error=RuntimeError("ElevenLabs error 429: busy"))
    engine = SpeechEngine(cloud, _Voice("kokoro"))
    await engine.render("The first sentence.")
    await engine.render("The second sentence.")
    assert cloud.calls == 2
