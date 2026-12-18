"""Stored common lines: a short line the cloud voice has said once is replayed from this PC."""
import asyncio
import os

from basil.voice.tts import ClipCache, SpeechEngine


class Cloud:
    name, cloud, voice_id, model = "elevenlabs", True, "v", "m"

    def __init__(self):
        self.calls, self.speed = 0, 1.0

    def _settings(self):
        return {"speed": self.speed}

    async def synthesize(self, text):
        self.calls += 1
        return b"RIFF" + text.encode(), "audio/wav"


def engine(tmp_path):
    out = SpeechEngine(Cloud())
    out.clips = ClipCache(tmp_path / "voice_cache")
    return out


def say(tts, text):
    return asyncio.run(tts.render(text))


def test_a_repeated_line_costs_one_call_even_offline(tmp_path):
    tts = engine(tmp_path)
    first = say(tts, "The kitchen light is on.")
    tts.offline_fn = lambda: True
    assert say(tts, "The kitchen light is on.").audio == first.audio
    assert tts.backend.calls == 1


def test_a_changed_speed_renders_afresh_and_long_lines_are_not_kept(tmp_path):
    tts = engine(tmp_path)
    say(tts, "Timer set.")
    tts.speed = 1.2
    say(tts, "Timer set.")
    long = "This is a long answer about your day. " * 4
    say(tts, long)
    say(tts, long)
    assert tts.backend.calls == 4


def test_only_the_most_recently_used_stay(tmp_path):
    tts = engine(tmp_path)
    tts.clips.KEEP = 2
    say(tts, "One.")
    say(tts, "Two.")
    for age, path in enumerate(sorted(tts.clips.folder.glob("*.wav"))):
        os.utime(path, (1000 + age, 1000 + age))
    say(tts, "Three.")
    assert len(list(tts.clips.folder.glob("*.wav"))) == 2
    say(tts, "Three.")
    assert tts.backend.calls == 3
