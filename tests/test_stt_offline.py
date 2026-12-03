"""Whisper loads from the local cache first, and downloads only when the model isn't there yet."""
from __future__ import annotations

import sys
import types

from basil.voice.stt import WhisperSTT


def _fake_whisper(monkeypatch, cached: bool):  # type: ignore[no-untyped-def]
    calls: list[dict] = []

    class WhisperModel:
        def __init__(self, name, **kw):  # type: ignore[no-untyped-def]
            calls.append(kw)
            if kw.get("local_files_only") and not cached:
                raise OSError("not in the cache")

    monkeypatch.setitem(sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=WhisperModel))
    return calls


def test_cached_model_loads_without_the_network(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    calls = _fake_whisper(monkeypatch, cached=True)
    WhisperSTT().warm()
    assert len(calls) == 1 and calls[0]["local_files_only"] is True


def test_missing_model_falls_back_to_the_one_time_download(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    calls = _fake_whisper(monkeypatch, cached=False)
    WhisperSTT().warm()
    assert len(calls) == 2 and "local_files_only" not in calls[1]
