"""Voice input in the one-click zip: the speech model it ships (runtime/stt) is used with no setting, and when speech to
text can't run the chat bar says what to do in plain words."""
from __future__ import annotations

import io
import json
import wave

import numpy as np
import pytest

from basil.voice import stt as stt_mod
from basil.voice.audio import pcm_to_wav


START, END, NO_TIMESTAMPS, BRACKET, SPACE, NO_CAPTIONS = 50, 51, 52, 7, 3, 53
WORDS = {10: " Turn", 11: " off", 12: " the", 13: " kitchen", 14: " lights."}


def model_folder(tmp_path):
    """The parts of a Hugging Face Whisper config.json the decoding reads, as whisper-base.en has them."""
    (tmp_path / "config.json").write_text(json.dumps({
        "decoder_start_token_id": START, "eos_token_id": END, "forced_decoder_ids": [[1, NO_TIMESTAMPS]],
        "suppress_tokens": [BRACKET], "begin_suppress_tokens": [SPACE, END]}), encoding="utf-8")
    (tmp_path / "added_tokens.json").write_text(json.dumps({"<|endoftext|>": END, "<|nocaptions|>": NO_CAPTIONS}),
                                                encoding="utf-8")
    return tmp_path


class FakeWhisper:
    """onnx-asr's WhisperHf as BundledSTT drives it. Left to itself it would end at once, then write "[" before
    every word: what English-only Whisper did under noise with onnx-asr's own decoding."""

    def __init__(self, no_speech: float = 0.0) -> None:
        self.asr = self
        self.no_speech = no_speech  # its score for "nobody is talking", right after the start token
        self.encoded: list[tuple[tuple[int, ...], int]] = []
        self.prompts: list[list[int]] = []

    def _encode(self, waveforms, lengths):  # type: ignore[no-untyped-def]
        self.encoded.append((waveforms.shape, int(lengths[0])))
        return "encoded"

    def _create_state(self):  # type: ignore[no-untyped-def]
        return {"steps": 0}

    def _decode(self, tokens, state, encoded):  # type: ignore[no-untyped-def]
        step = state["steps"]
        if step == 0:
            self.prompts.append(tokens[0].tolist())
        scores = np.zeros((1, tokens.shape[1], 60), dtype=np.float32)
        want = list(WORDS)[step] if step < len(WORDS) else END
        scores[0, -1, want] = 5
        scores[0, -1, BRACKET] = 8
        if step == 0:
            scores[0, -1, END] = 9
            scores[0, -1, SPACE] = 9
            scores[0, 0, NO_CAPTIONS] = self.no_speech
        return scores, {"steps": step + 1}

    def _decode_tokens(self, tokens):  # type: ignore[no-untyped-def]
        return type("Result", (), {"text": "".join(WORDS.get(int(t), "?") for t in tokens).removeprefix(" ")})()


def wav_at(rate: int, seconds: float = 1.0) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes((np.sin(np.arange(int(rate * seconds)) / 20) * 8000).astype(np.int16).tobytes())
    return buf.getvalue()


def test_the_built_in_model_is_the_default_when_the_zip_has_it(tmp_path, monkeypatch):
    monkeypatch.setattr(stt_mod, "BUNDLED_STT", tmp_path)
    monkeypatch.setattr(stt_mod, "_faster_whisper_loads", lambda: True)  # even a working faster-whisper comes second
    monkeypatch.setattr(stt_mod.importlib.util, "find_spec", lambda name: object())
    assert isinstance(stt_mod.build_stt("faster-whisper", "base.en", "cpu"), stt_mod.BundledSTT)
    parakeet = stt_mod.build_stt("parakeet", "base.en", "cpu")
    assert isinstance(parakeet.fallback, stt_mod.BundledSTT)  # and it is Parakeet's backup
    monkeypatch.setattr(stt_mod, "BUNDLED_STT", tmp_path / "missing")
    assert isinstance(stt_mod.build_stt("faster-whisper", "base.en", "cpu"), stt_mod.WhisperSTT)


async def test_it_hears_wav_at_any_rate_with_the_models_own_decoding_rules(tmp_path):
    model = FakeWhisper()
    stt = stt_mod.BundledSTT(folder=model_folder(tmp_path), model_obj=model)
    assert stt.name == "whisper"
    assert await stt.transcribe(wav_at(44100)) == "Turn off the kitchen lights."
    (shape, length), = model.encoded
    assert shape[0] == 1 and abs(length - 16000) <= 1 and shape[1] == length  # one clip, resampled to 16 kHz
    assert model.prompts == [[START, NO_TIMESTAMPS]]  # no language or task token for an English-only model
    assert await stt.transcribe(pcm_to_wav(np.zeros(1000, dtype=np.float32), 16000)) == ""  # too short to be words
    assert len(model.encoded) == 1
    with pytest.raises(stt_mod.STTUnavailable, match="WAV"):
        await stt.transcribe(b"OggS not a wav")


async def test_silence_and_hum_are_heard_as_nothing(tmp_path):
    folder = model_folder(tmp_path)
    # 60 tokens scored 0 and "no speech" scored 8: its odds are ~0.98, as for silence; scored 4 (~0.48) it is speech
    assert await stt_mod.BundledSTT(folder=folder, model_obj=FakeWhisper(no_speech=8)).transcribe(wav_at(16000)) == ""
    assert await stt_mod.BundledSTT(folder=folder, model_obj=FakeWhisper(no_speech=4)).transcribe(
        wav_at(16000)) == "Turn off the kitchen lights."


async def test_a_clip_longer_than_whisper_hears_is_cut_to_30_seconds(tmp_path):
    model = FakeWhisper()
    await stt_mod.BundledSTT(folder=model_folder(tmp_path), model_obj=model).transcribe(wav_at(16000, 45.0))
    assert model.encoded == [((1, 16000 * 30), 16000 * 30)]


async def test_a_rambling_decode_stops(tmp_path):
    model = FakeWhisper()
    model._decode = lambda tokens, state, encoded: (np.eye(60, dtype=np.float32)[None, None, 10], state)  # never ends
    stt = stt_mod.BundledSTT(folder=model_folder(tmp_path), model_obj=model)
    heard = await stt.transcribe(wav_at(16000, 2.0))
    assert 0 < heard.count("Turn") <= 2 * 8 + 12


def test_onnx_asr_still_has_what_the_decoding_uses():
    pytest.importorskip("onnx_asr")
    import inspect

    from onnx_asr.adapters import AsrAdapter
    from onnx_asr.models.whisper import WhisperHf

    for name in ("_encode", "_create_state", "_decode", "_decode_tokens"):
        assert callable(getattr(WhisperHf, name, None)), name
    assert "self.asr = asr" in inspect.getsource(AsrAdapter.__init__)


def plain(message: str) -> None:
    """What to do, in the user's terms: no package names, no commands, never the source's own name."""
    assert "Typing works" in message
    for word in ("pip", "basil", "Basil", "install basil", "faster-whisper", "BASIL_"):
        assert word not in message, word


async def test_a_model_that_cannot_load_says_what_to_do(tmp_path):
    stt = stt_mod.BundledSTT(folder=tmp_path / "gone")
    with pytest.raises(stt_mod.STTUnavailable) as err:
        await stt.transcribe(wav_at(16000))
    assert str(err.value) == stt_mod.CANT_START
    plain(str(err.value))


async def test_no_speech_to_text_reads_plainly_in_both_kinds_of_install(monkeypatch):
    monkeypatch.setattr(stt_mod, "one_zip", lambda: True)
    with pytest.raises(stt_mod.STTUnavailable) as err:
        await stt_mod.NullSTT().transcribe(b"RIFF")
    assert str(err.value) == stt_mod.CANT_START and "one-click zip" in str(err.value)
    monkeypatch.setattr(stt_mod, "one_zip", lambda: False)
    with pytest.raises(stt_mod.STTUnavailable) as err:
        await stt_mod.NullSTT().transcribe(b"RIFF")
    assert str(err.value) == stt_mod.NOT_SET_UP
    plain(stt_mod.CANT_START)
    plain(stt_mod.NOT_SET_UP)


def test_the_folder_the_app_reads_is_where_the_build_puts_it():
    from pathlib import Path

    root = Path(stt_mod.__file__).resolve().parents[2]
    assert stt_mod.BUNDLED_STT == root / "runtime" / "stt" / "whisper-base.en"
    text = (root / "scripts" / "build_release.py").read_text(encoding="utf-8")
    assert '"runtime", "stt", os.path.basename(' in text
    assert 'STT_EXTRA = "stt"' in text and 'stt = ["onnx-asr' in (root / "pyproject.toml").read_text(encoding="utf-8")
    common = (root / "installer" / "common.ps1").read_text(encoding="utf-8")
    assert "@('runtime'," in common  # the updater replaces runtime\ whole, so a signed update carries the model


def _build_release():
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location("build_release",
                                                  Path(stt_mod.__file__).resolve().parents[2] / "scripts" / "build_release.py")
    br = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(br)
    return br


def test_the_build_checks_the_speech_models_notice(tmp_path):
    br = _build_release()
    model = tmp_path / "whisper-base.en"
    model.mkdir()
    with pytest.raises(br.BuildError, match="MODEL.json"):
        br.stt_model(str(model))
    (model / "model.onnx").write_bytes(b"w")
    info = {"name": "Whisper base.en", "source": "https://example.test/m", "revision": "abc", "license": "Apache-2.0",
            "sha256": {"model.onnx": "50e721e49c013f00c62cf59f2163542a9d8df02464efeb615d31051b0fddc326"}}
    (model / "MODEL.json").write_text(json.dumps(info), encoding="utf-8")
    with pytest.raises(br.BuildError, match="LICENSE"):
        br.stt_model(str(model))
    (model / "LICENSE").write_text("Apache License\n", encoding="utf-8")
    assert br.stt_model(str(model)) == info
    (model / "MODEL.json").write_text(json.dumps({**info, "license": "GPL-3.0"}), encoding="utf-8")
    with pytest.raises(br.BuildError, match="GPL"):
        br.stt_model(str(model))


def test_a_speech_model_needs_the_cpp_runtime_onnxruntime_loads(tmp_path, monkeypatch):
    br = _build_release()
    monkeypatch.setattr(br, "check_python_zip", lambda *a: None)
    model = tmp_path / "whisper-base.en"
    model.mkdir()
    (model / "MODEL.json").write_text(json.dumps({"name": "W", "source": "s", "revision": "r", "license": "MIT",
                                                  "sha256": {}}), encoding="utf-8")
    (model / "LICENSE").write_text("MIT\n", encoding="utf-8")
    monkeypatch.setattr(br, "stt_model", lambda path: {})  # the model's own checks: test above
    vc = tmp_path / "vc"
    vc.mkdir()
    (vc / "msvcp140.dll").write_bytes(b"MZ")  # msvcp140_1.dll missing
    for given in (None, str(vc)):
        with pytest.raises(br.BuildError, match="msvcp140_1.dll"):
            br.build("app", "py.zip", "0" * 64, "wheels", "inst", str(tmp_path / "out.zip"), stt=str(model),
                     vc_runtime=given)


def test_the_stt_wheels_count_only_with_a_speech_model(tmp_path):
    br = _build_release()
    (tmp_path / "pyproject.toml").write_text('[project]\ndependencies = ["numpy"]\n[project.optional-dependencies]\n'
                                             'stt = ["onnx-asr>=0.12", "onnxruntime>=1.20"]\n', encoding="utf-8")
    assert br.core_requirements(str(tmp_path)) == ["numpy"]
    assert br.core_requirements(str(tmp_path), br.STT_EXTRA) == ["numpy", "onnx-asr>=0.12", "onnxruntime>=1.20"]


async def test_a_wav_with_a_tiny_sample_rate_is_refused_not_stretched(tmp_path, monkeypatch):
    """A 1 MB WAV that says it was recorded at 50 Hz would be stretched to 160 million samples (over 1.8 GB) before the
    30-second cut. Any signed-in device, or a script on this PC, can send one. Refused instead, with nothing resampled."""
    stretched: list[int] = []
    monkeypatch.setattr(np, "interp", lambda x, xp, fp: stretched.append(len(x)) or np.zeros(len(x), np.float32))
    stt = stt_mod.BundledSTT(folder=model_folder(tmp_path), model_obj=FakeWhisper())
    with pytest.raises(stt_mod.STTUnavailable, match="sample rate"):
        await stt.transcribe(wav_at(50, 20.0))
    assert stretched == []


async def test_a_long_clip_is_cut_before_it_is_resampled(tmp_path, monkeypatch):
    stretched: list[int] = []
    real = np.interp
    monkeypatch.setattr(np, "interp", lambda x, xp, fp: stretched.append(len(x)) or real(x, xp, fp))
    model = FakeWhisper()
    await stt_mod.BundledSTT(folder=model_folder(tmp_path), model_obj=model).transcribe(wav_at(8000, 120.0))
    assert stretched and max(stretched) <= 16000 * 30 + 2  # only the 30 seconds Whisper hears
    assert model.encoded == [((1, 16000 * 30), 16000 * 30)]


def test_the_cpp_runtime_must_be_microsofts_redist_copy_not_system32(tmp_path):
    """Microsoft lets an app ship the msvcp140 files from Visual Studio's Redist folder; the copies Windows keeps in
    System32 are the PC's own. A --vc-runtime there is refused before anything is built."""
    br = _build_release()
    for bad in (r"C:\Windows\System32", r"c:\windows\SysWOW64\\", "C:/WINDOWS/system32/"):
        with pytest.raises(br.BuildError, match="Redist"):
            br.check_vc_runtime_source(bad)
    br.check_vc_runtime_source(r"C:\Program Files\Microsoft Visual Studio\2022\Community\VC\Redist\MSVC\14.44.35112"
                               r"\x64\Microsoft.VC143.CRT")


def test_the_speech_models_files_are_checked_against_model_json(tmp_path):
    br = _build_release()
    model = tmp_path / "whisper-base.en"
    model.mkdir()
    (model / "LICENSE").write_text("MIT\n", encoding="utf-8")
    (model / "encoder_model_int8.onnx").write_bytes(b"weights")
    good = "b1d5b0ef8d5e8e5f0c3e5ba09b3a5e8b4c7fcb3e0f0a8f1d6c2e9b7a4d3c2b1a"
    info = {"name": "W", "source": "s", "revision": "r", "license": "MIT", "sha256": {"encoder_model_int8.onnx": good}}
    (model / "MODEL.json").write_text(json.dumps(info), encoding="utf-8")
    with pytest.raises(br.BuildError, match="encoder_model_int8.onnx"):
        br.stt_model(str(model))  # the bytes aren't the ones MODEL.json names
    import hashlib

    info["sha256"] = {"encoder_model_int8.onnx": hashlib.sha256(b"weights").hexdigest()}
    (model / "MODEL.json").write_text(json.dumps(info), encoding="utf-8")
    assert br.stt_model(str(model))["sha256"] == info["sha256"]
    info["sha256"] = {**info["sha256"], "missing.onnx": "0" * 64}
    (model / "MODEL.json").write_text(json.dumps(info), encoding="utf-8")
    with pytest.raises(br.BuildError, match="missing.onnx"):
        br.stt_model(str(model))
    del info["sha256"]
    (model / "MODEL.json").write_text(json.dumps(info), encoding="utf-8")
    with pytest.raises(br.BuildError, match="sha256"):
        br.stt_model(str(model))  # a model with no checksums isn't shipped
