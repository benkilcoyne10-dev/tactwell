"""In-process Kokoro voice: picked when its model files exist, renders WAV, falls back to Piper/browser."""
from __future__ import annotations

import io
import sys
import types
import wave

import numpy as np

from basil.voice.tts import KokoroLocalTTS, KokoroTTS, build_tts


class FakeKokoro:
    calls: list = []

    def __init__(self, model, voices):
        self.model, self.voices = model, voices

    def create(self, text, voice, speed, lang):
        FakeKokoro.calls.append((voice, lang))
        return np.zeros(2400, dtype=np.float32) + 0.1, 24000


async def test_local_kokoro_renders_wav(monkeypatch):
    monkeypatch.setitem(sys.modules, "kokoro_onnx", types.SimpleNamespace(Kokoro=FakeKokoro))
    tts = KokoroLocalTTS("m.onnx", "v.bin", "bm_lewis")
    audio, mime = await tts.synthesize("Hello the user.")
    with wave.open(io.BytesIO(audio)) as w:
        assert w.getframerate() == 24000 and w.getnframes() == 2400
    assert mime == "audio/wav" and FakeKokoro.calls[-1] == ("bm_lewis", "en-gb")
    await KokoroLocalTTS("m", "v", "af_bella").synthesize("Hi.")
    assert FakeKokoro.calls[-1] == ("af_bella", "en-us")


def test_build_prefers_local_files(settings, tmp_path):
    settings.tts_backend = "kokoro"
    settings.kokoro_model = str(tmp_path / "missing.onnx")
    settings.kokoro_voices = str(tmp_path / "missing.bin")
    assert isinstance(build_tts(settings).backend, KokoroTTS)  # no files: the HTTP server backend
    (tmp_path / "k.onnx").write_bytes(b"x")
    (tmp_path / "v.bin").write_bytes(b"x")
    settings.kokoro_model, settings.kokoro_voices = str(tmp_path / "k.onnx"), str(tmp_path / "v.bin")
    assert isinstance(build_tts(settings).backend, KokoroLocalTTS)


def test_the_faster_int8_model_is_used_when_it_is_there(settings, tmp_path):
    settings.tts_backend = "kokoro"
    (tmp_path / "kokoro-v1.0.onnx").write_bytes(b"x")
    (tmp_path / "v.bin").write_bytes(b"x")
    settings.kokoro_model, settings.kokoro_voices = str(tmp_path / "kokoro-v1.0.onnx"), str(tmp_path / "v.bin")
    assert build_tts(settings).backend.model_path.endswith("kokoro-v1.0.onnx")  # no int8 file: the full model
    (tmp_path / "kokoro-v1.0.int8.onnx").write_bytes(b"x")
    assert build_tts(settings).backend.model_path.endswith("kokoro-v1.0.int8.onnx")
    settings.kokoro_fast = False  # KOKORO_FAST=false keeps the full-size model
    assert build_tts(settings).backend.model_path.endswith("kokoro-v1.0.onnx")
