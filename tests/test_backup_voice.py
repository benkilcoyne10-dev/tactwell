"""The local voice that stands in for the cloud one is checked at start, and the user hears once if it's broken."""
from types import SimpleNamespace

from basil.app import BasilApp
from basil.voice.tts import SpeechEngine


class _Voice:
    def __init__(self, name: str, cloud: bool = False, fails: bool = False) -> None:
        self.name, self.cloud, self.fails = name, cloud, fails

    async def synthesize(self, text: str):
        if self.fails:
            raise ValueError("Voice bm_nobody not found")
        return b"wav", "audio/wav"


async def test_the_backup_is_rendered_and_a_broken_one_is_reported() -> None:
    assert await SpeechEngine(_Voice("elevenlabs", cloud=True), _Voice("kokoro")).check_backup() is True
    assert await SpeechEngine(_Voice("elevenlabs", cloud=True), _Voice("kokoro", fails=True)).check_backup() is False
    assert await SpeechEngine(_Voice("elevenlabs", cloud=True)).check_backup() is False  # no local files at all
    assert await SpeechEngine(_Voice("kokoro")).check_backup() is None  # no cloud voice to stand in for


async def test_the_user_is_told_once_until_it_has_worked_again() -> None:
    settings: dict[str, str] = {}
    said: list[str] = []
    answer = {"ok": False}

    async def check():
        return answer["ok"]

    async def notify(kind, text, **_):
        said.append(text)

    app = SimpleNamespace(tts=SimpleNamespace(check_backup=check), notifier=SimpleNamespace(notify=notify),
                          db=SimpleNamespace(get_setting=settings.get, set_setting=settings.__setitem__))
    for ok in (False, False, True, False):
        answer["ok"] = ok
        await BasilApp._check_backup_voice(app)
    assert len(said) == 2
