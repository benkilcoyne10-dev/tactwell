"""A speech model that failed to load is tried again; one that isn't there is not."""
from __future__ import annotations

from basil.voice import stt


def _listener(monkeypatch, errors):  # type: ignore[no-untyped-def]
    now, calls = [1000.0], []

    def load():  # type: ignore[no-untyped-def]
        calls.append(1)
        if errors:
            raise errors.pop(0)
        return object()

    monkeypatch.setattr(stt, "_load_parakeet", load)
    monkeypatch.setattr(stt.time, "monotonic", lambda: now[0])
    return stt.ParakeetSTT(), now, calls


def test_a_passing_load_failure_is_tried_again_after_the_wait(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    ears, now, calls = _listener(monkeypatch, [OSError("file in use")])
    assert not ears._usable()
    now[0] += stt.PARAKEET_RETRY_S - 1
    assert not ears._usable() and len(calls) == 1
    now[0] += 1
    assert ears._usable() and ears.broken == "" and len(calls) == 2


def test_a_missing_model_is_not_tried_again(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    ears, now, calls = _listener(monkeypatch, [stt.STTUnavailable("Parakeet isn't downloaded")])
    assert not ears._usable()
    now[0] += 86400
    assert not ears._usable() and len(calls) == 1
