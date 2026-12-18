"""A transcript stuck on one word is taken once."""
from __future__ import annotations

import asyncio

from basil.voice.stt import ParakeetSTT, unlooped


def test_a_word_stuck_in_a_loop_is_said_once() -> None:
    assert unlooped("Yes. " * 40) == "Yes."
    assert unlooped("Yeah. Yeah. Yeah. Yeah. Yeah. Yeah.") == "Yeah."
    assert unlooped("Okay, send it. Yes. Yes. Yes. Yes. Yes.") == "Okay, send it. Yes."


def test_a_phrase_stuck_in_a_loop_is_said_once() -> None:
    assert unlooped("thank you. " * 12) == "thank you."
    assert unlooped("I'm going to go " * 5 + "home") == "I'm going to go home"


def test_what_owner_really_said_stays() -> None:
    for said in ("No, no, no, that's not it.", "What's the plan for tomorrow?", "Yes.", "",
                 "ha ha ha", "It was really, really, really good.", "one two three four one two three five"):
        assert unlooped(said) == said


def test_the_backups_loop_is_caught_too() -> None:
    class Whisper:
        def _transcribe(self, audio: bytes) -> str:
            return "Yes. " * 30

    stt = ParakeetSTT(fallback=Whisper(), model_obj=object())
    assert asyncio.run(stt.transcribe(b"OggS not a wav")) == "Yes."


def test_repeated_digits_are_a_pin_not_a_stuck_model():
    for said in ("confirm pin one one one one", "confirm pin 7 7 7 7 7 7", "the code is one two one two one two one two"):
        assert unlooped(said) == said
    assert unlooped("one " * 60) == "one"
