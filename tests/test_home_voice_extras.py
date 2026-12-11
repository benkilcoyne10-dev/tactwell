"""Home map, ONNX speech-to-text, Kokoro voice, Smart Turn and the wake-word gate."""
from __future__ import annotations

import json
from types import SimpleNamespace

import numpy as np
import pytest

from basil.memory.home import layout_prompt, load_home_layout
from basil.voice import stt as stt_mod
from basil.voice.audio import EnergyVAD, pcm_to_wav
from basil.voice.local_mic import LocalMicListener
from basil.voice.tts import KokoroTTS, build_tts
from basil.voice.turns import SmartTurn, WakeGate, log_mel

LAYOUT = {
    "name": "Test house",
    "facts": {"heating": "hot-water baseboard"},
    "floors": [{"id": "main", "name": "Main floor", "width": 10, "depth": 10, "rooms": [
        {"id": "kitchen", "name": "Kitchen", "x": 0, "y": 0, "w": 5, "h": 5, "size": "9 x 9", "device_room": "kitchen"},
        {"id": "living", "name": "Living room", "x": 5, "y": 0, "w": 5, "h": 5}]}],
    "doors": [{"id": "back", "name": "Back door", "between": ["kitchen", "patio"]}],
    "adjacent": [["kitchen", "living"]],
}


# ------------------------------------------------------------------ home map
def test_layout_loads_and_describes_the_house(tmp_path):
    path = tmp_path / "home_layout.json"
    path.write_text(json.dumps(LAYOUT), encoding="utf-8")
    layout = load_home_layout(path)
    text = layout_prompt(layout)
    assert "Kitchen (9 x 9 ft; devices: kitchen)" in text
    assert "Back door (Kitchen to patio)" in text and "Kitchen-Living room" in text
    assert "heating: hot-water baseboard" in text


def test_missing_or_broken_layout_is_ignored(tmp_path):
    assert load_home_layout(tmp_path / "nope.json") is None
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    assert load_home_layout(bad) is None
    assert layout_prompt(None) == ""


def test_app_puts_the_layout_in_the_system_prompt(settings, fake_client, tmp_path):
    from basil.app import BasilApp

    path = tmp_path / "layout.json"
    path.write_text(json.dumps(LAYOUT), encoding="utf-8")
    settings.home_layout = str(path)
    app = BasilApp(settings, client=fake_client, background=False)
    try:
        assert "Test house" in app.brain.system_blocks[0]["text"]
        assert app.home_layout["name"] == "Test house"
    finally:
        app.db.close()


# ------------------------------------------------------------------ speech to text
class FakeAsr:
    def __init__(self) -> None:
        self.calls: list[tuple[int, int]] = []

    def recognize(self, samples, sample_rate=16000, language=None):
        self.calls.append((len(samples), sample_rate))
        return " lock the back door "


async def test_onnx_whisper_decodes_wav_and_transcribes():
    model = FakeAsr()
    stt = stt_mod.OnnxWhisperSTT(model_obj=model)
    wav = pcm_to_wav(np.sin(np.linspace(0, 400, 16000)).astype(np.float32) * 0.3, 16000)
    assert await stt.transcribe(wav) == "lock the back door"
    assert model.calls == [(16000, 16000)]


async def test_onnx_whisper_skips_tiny_clips_and_rejects_non_wav():
    stt = stt_mod.OnnxWhisperSTT(model_obj=FakeAsr())
    assert await stt.transcribe(pcm_to_wav(np.zeros(1000, dtype=np.float32), 16000)) == ""
    with pytest.raises(stt_mod.STTUnavailable):
        await stt.transcribe(b"definitely not audio")


def test_build_stt_falls_back_when_faster_whisper_cannot_load(monkeypatch):
    monkeypatch.setattr(stt_mod, "_faster_whisper_loads", lambda: False)
    monkeypatch.setattr(stt_mod.importlib.util, "find_spec", lambda name: object() if name == "onnx_asr" else None)
    assert isinstance(stt_mod.build_stt("faster-whisper", "base.en", "cpu"), stt_mod.OnnxWhisperSTT)
    assert isinstance(stt_mod.build_stt("onnx-whisper", "base.en", "cpu"), stt_mod.OnnxWhisperSTT)
    assert isinstance(stt_mod.build_stt("none", "base.en", "cpu"), stt_mod.NullSTT)


# ------------------------------------------------------------------ Kokoro
class FakeResp:
    def __init__(self, status: int, body: bytes) -> None:
        self.status, self.body = status, body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return None

    async def read(self):
        return self.body

    async def text(self):
        return self.body.decode()


class FakeSession:
    def __init__(self, status=200, body=b"RIFFxxxxWAVE") -> None:
        self.status, self.body, self.posts = status, body, []

    def post(self, url, json=None):
        self.posts.append((url, json))
        return FakeResp(self.status, self.body)


async def test_kokoro_posts_openai_speech_request():
    session = FakeSession()
    audio, mime = await KokoroTTS("http://127.0.0.1:8880/", "bm_george", session=session).synthesize("Hello")
    url, body = session.posts[0]
    assert url == "http://127.0.0.1:8880/v1/audio/speech"
    assert body["voice"] == "bm_george" and body["response_format"] == "wav" and body["input"] == "Hello"
    assert mime == "audio/wav" and audio.startswith(b"RIFF")


async def test_kokoro_errors_fall_back(settings):
    settings.tts_backend = "kokoro"
    settings.kokoro_model = "no/such/kokoro.onnx"  # force the Kokoro-FastAPI server backend
    engine = build_tts(settings)
    engine.backend._session = FakeSession(status=503, body=b"down")
    speech = await engine.render("Hello")
    assert engine.name == "kokoro" and "503" in (engine.last_error or "")
    assert speech.audio is None  # no Piper voice in the test settings, so the browser speaks


# ------------------------------------------------------------------ Smart Turn + VAD
def test_smart_turn_sees_a_quiet_mic_and_a_loud_one_alike():
    """Smart Turn v3 reads Whisper features of a waveform scaled to unit variance (Pipecat's v3 analyzer): the same
    sentence at two mic levels must give the model the same picture."""
    seen: list[np.ndarray] = []

    class Spy:
        def get_inputs(self):  # type: ignore[no-untyped-def]
            return [type("I", (), {"name": "input_features"})()]

        def run(self, _names, feeds):  # type: ignore[no-untyped-def]
            seen.append(feeds["input_features"])
            return [np.array([[0.7]], dtype=np.float32)]

    t = np.arange(16000 * 3) / 16000
    voice = (np.sin(2 * np.pi * 180 * t) * (1 + np.sin(2 * np.pi * 3 * t))).astype(np.float32)
    turn = SmartTurn("x.onnx", session=Spy())
    assert turn.probability(0.01 * voice) == pytest.approx(0.7) and turn.probability(0.3 * voice) == pytest.approx(0.7)
    assert seen[0].shape == (1, 80, 800)
    assert np.abs(seen[0] - seen[1]).max() < 0.05


def test_log_mel_matches_whisper_shape():
    feats = log_mel(np.random.default_rng(0).normal(0, 0.1, 16000 * 3).astype(np.float32))
    assert feats.shape == (80, 800) and feats.dtype == np.float32
    assert feats.max() <= 2.5


class FakeSession2:
    def __init__(self, value: float) -> None:
        self.value = value

    def get_inputs(self):
        return [SimpleNamespace(name="input_features")]

    def run(self, _outputs, feeds):
        assert feeds["input_features"].shape == (1, 80, 800)
        return [np.array([[self.value]], dtype=np.float32)]


def test_smart_turn_thresholds_and_logits():
    assert SmartTurn("x.onnx", session=FakeSession2(0.9))(np.zeros(16000, np.float32))
    assert not SmartTurn("x.onnx", session=FakeSession2(0.1))(np.zeros(16000, np.float32))
    assert SmartTurn("x.onnx", session=FakeSession2(4.0)).probability(np.zeros(16000, np.float32)) > 0.9


def _speech(seconds: float) -> np.ndarray:
    return (np.sin(np.linspace(0, 2000 * seconds, int(16000 * seconds))) * 0.2).astype(np.float32)


def test_vad_waits_while_smart_turn_says_unfinished():
    asked: list[int] = []

    def not_done(audio):
        asked.append(len(audio))
        return False

    vad = EnergyVAD(end_of_turn=not_done, silence_ms=300, max_hold_ms=1500)
    assert vad.feed(_speech(1.0)) == []
    assert vad.feed(np.zeros(int(16000 * 0.6), np.float32)) == []  # paused, but "not finished"
    assert asked
    done = vad.feed(np.zeros(int(16000 * 1.2), np.float32))  # hold limit reached
    assert len(done) == 1


def test_vad_ends_early_when_smart_turn_says_finished():
    vad = EnergyVAD(end_of_turn=lambda audio: True, silence_ms=300)
    vad.feed(_speech(1.0))
    assert len(vad.feed(np.zeros(int(16000 * 0.4), np.float32))) == 1


# ------------------------------------------------------------------ wake gate
class FakeWakeModel:
    def __init__(self) -> None:
        self.hot = False

    def predict(self, frame):
        assert frame.dtype == np.int16 and frame.size == 1280
        return {"basil": 0.9 if self.hot else 0.01}


def test_wake_gate_arms_for_a_window():
    now = [100.0]
    model = FakeWakeModel()
    gate = WakeGate("x.onnx", model=model, window_s=5, clock=lambda: now[0])
    assert not gate.feed(np.zeros(1280 * 2, np.float32)) and not gate.armed()
    model.hot = True
    assert gate.feed(np.zeros(1280 * 2, np.float32)) and gate.armed()  # two frames in a row (Dec 7)
    now[0] += 6
    assert not gate.armed()


async def test_mic_skips_transcribing_until_the_wake_model_fires():
    calls: list[bool] = []

    class Pipe:
        _awake_until: dict = {}

        async def handle_audio(self, audio, room, require_wake):
            calls.append(require_wake)
            return SimpleNamespace(to_dict=lambda: {"ok": True})

    model = FakeWakeModel()
    mic = LocalMicListener(Pipe(), vad=EnergyVAD(silence_ms=300),
                           wake_gate=WakeGate("x.onnx", model=model, window_s=5))
    await mic.feed(_speech(0.8))
    await mic.feed(np.zeros(int(16000 * 0.5), np.float32))
    assert calls == []  # heard speech, no wake word: never sent to speech-to-text
    model.hot = True
    await mic.feed(_speech(0.8))
    await mic.feed(np.zeros(int(16000 * 0.5), np.float32))
    assert calls == [False]
