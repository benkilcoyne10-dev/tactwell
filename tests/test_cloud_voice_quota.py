"""When the cloud voice's monthly allowance runs out, the user is told once."""
from types import SimpleNamespace

from basil.app import BasilApp
from basil.voice.tts import SpeechEngine


class Cloud:
    name, cloud, out = "elevenlabs", True, True

    async def synthesize(self, text):  # type: ignore[no-untyped-def]
        if self.out:
            raise RuntimeError('ElevenLabs error 401: {"detail":{"status":"quota_exceeded"}}')
        return b"RIFFok", "audio/wav"


class Local:
    name = "local"

    async def synthesize(self, text):  # type: ignore[no-untyped-def]
        return b"RIFFlocal", "audio/wav"


async def test_told_once_until_the_cloud_voice_answers_again(db) -> None:  # type: ignore[no-untyped-def]
    said = []

    async def notify(kind, text, **kw):  # type: ignore[no-untyped-def]
        said.append((text, kw))

    app = SimpleNamespace(db=db, notifier=SimpleNamespace(notify=notify))
    cloud = Cloud()
    engine = SpeechEngine(cloud, Local())
    engine.on_quota = lambda out: BasilApp.cloud_voice_quota(app, out)  # type: ignore[arg-type]
    assert (await engine.render("one")).audio == b"RIFFlocal"
    await engine.render("two")
    assert len(said) == 1 and said[0][1] == {"speak": False}
    cloud.out = False
    await engine.render("three")
    cloud.out = True
    await engine.render("four")
    assert len(said) == 2
