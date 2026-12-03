"""First-use libraries are imported on a side thread at start, and a missing one never stops Basil."""
from __future__ import annotations

import importlib.util
import sys
import threading

import pytest

from basil import preload


def _installed(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except ModuleNotFoundError:  # the parent package is missing
        return False


def test_loads_what_exists_and_skips_what_does_not() -> None:
    assert preload.load(("json", "no_such_library_zz")) == ["json"]


def test_every_listed_library_imports_here_on_a_side_thread() -> None:
    thread = preload.start()
    assert thread is not threading.main_thread() and thread.daemon
    thread.join(60)
    assert not thread.is_alive()
    missing = [n for n in preload.LIBRARIES if not _installed(n)]
    assert [n for n in preload.LIBRARIES if n not in sys.modules and n not in missing] == []
    if missing:
        pytest.skip("optional libraries not installed: " + ", ".join(missing))


def test_no_speech_or_sound_library_is_preloaded() -> None:
    audio = ("sounddevice", "vosk", "onnxruntime", "kokoro_onnx", "faster_whisper", "onnx_asr", "openwakeword", "piper")
    assert not [n for n in preload.LIBRARIES if n.startswith(audio)]
