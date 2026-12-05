"""The downloaded voice: nothing arrives without a yes, only checked files are kept. No network, no model."""
from __future__ import annotations

import argparse
import hashlib
import io

import pytest

from basil.__main__ import cmd_voice_download
from basil.config import Settings
from basil.voice import supertonic
from basil.voice.tts import build_tts

DATA = b"made-up model bytes"


@pytest.fixture
def small(monkeypatch):
    """One tiny pretend file in place of the real list."""
    monkeypatch.setattr(supertonic, "FILES", {"onnx/a.onnx": (len(DATA), hashlib.sha256(DATA).hexdigest())})


def test_only_a_file_that_matches_is_kept(tmp_path, small):
    asked: list = []

    def opener(body):
        def open_(request, timeout=0):
            asked.append(request.full_url)
            return io.BytesIO(body)
        return open_

    for bad in (DATA[:-1], DATA + b"more", b"x" * len(DATA)):
        with pytest.raises(RuntimeError, match="thrown away"):
            supertonic.download(tmp_path, opener=opener(bad))
        assert not any(p.is_file() for p in tmp_path.rglob("*"))
    supertonic.download(tmp_path, opener=opener(DATA))
    supertonic.download(tmp_path, opener=opener(DATA))  # already there: nothing asked again
    assert (tmp_path / "onnx" / "a.onnx").read_bytes() == DATA and len(asked) == 4
    assert asked[0] == f"{supertonic.SOURCE}/resolve/{supertonic.REVISION}/onnx/a.onnx"


@pytest.mark.parametrize("answer", ["", "no", "y", EOFError])
def test_without_a_yes_nothing_is_downloaded(tmp_path, monkeypatch, capsys, answer):
    def ask(prompt):
        if answer is EOFError:
            raise EOFError
        return answer

    monkeypatch.setattr("builtins.input", ask)
    monkeypatch.setattr(supertonic, "download", lambda *a, **k: pytest.fail("downloaded without a yes"))
    assert cmd_voice_download(Settings(supertonic_dir=str(tmp_path)), argparse.Namespace()) == 1
    shown = capsys.readouterr().out
    assert "Open RAIL-M" in shown and "forbids some uses" in shown and "267 MB" in shown


def test_it_is_the_voice_only_once_it_is_there(tmp_path, monkeypatch):
    settings = Settings(supertonic_dir=str(tmp_path), piper_voice=str(tmp_path / "none.onnx"))
    assert build_tts(settings).name == "browser"
    monkeypatch.setattr(supertonic, "ready", lambda folder: True)
    assert build_tts(settings).name == "supertonic"
    settings.tts_backend = "browser"  # chosen on purpose: left alone
    assert build_tts(settings).name == "browser"


def test_a_part_downloaded_voice_is_not_ready(tmp_path):
    (tmp_path / "LICENSE").write_bytes(b"short")
    assert not supertonic.ready(tmp_path)


def test_text_is_tidied_and_split_at_sentences():
    assert supertonic.tidy("two  tickets @ 20 — e.g., cheap") == "two tickets at 20 - for example, cheap."
    assert supertonic.chunks("One. Two. Three.", limit=9) == ["One. Two.", "Three."]
    long = supertonic.chunks("word " * 200)
    assert all(len(c) <= supertonic.MAX_CHARS for c in long) and " ".join(long).split() == ["word"] * 200
