"""One public name: said on the way out, heard on the way in. The source still spells the old one."""
import logging
from pathlib import Path

from basil.__main__ import public_name
from basil.brand import IDENT, INTERNAL, NAME, heard, said
from basil.voice.stt import NullSTT, build_stt
from basil.voice.wakeword import WakeWordMatcher


def test_out_renames_text_but_not_keys_or_links():
    assert NAME == "Tactwell" and IDENT == "tactwell"
    assert said(f"{INTERNAL}'s staff") == f"{NAME}'s staff"
    assert said({"tab": INTERNAL, "url": f"/?tab={INTERNAL}", "t": [f"Ask {INTERNAL}."], "id": f"{INTERNAL}App"}) == {
        "tab": INTERNAL, "url": f"/?tab={INTERNAL}", "t": [f"Ask {NAME}."], "id": f"{INTERNAL}App"}
    assert said(b'{"a": "Basil is up\\nBasil", "k": "Basil"}') == b'{"a": "Tactwell is up\\nTactwell", "k": "Basil"}'
    record = logging.LogRecord("basil", 20, "x", 1, f"{INTERNAL} heard %r", (f"{INTERNAL}, lights",), None)
    assert public_name(record)
    assert record.getMessage() == f"{NAME} heard '{INTERNAL}, lights'"  # what was heard is left alone


def test_the_new_name_wakes_it_however_speech_to_text_writes_it():
    matcher = WakeWordMatcher(IDENT)
    for words in ("Hey Tactwell, lights off", "Tacked well, lights off", "Okay, tact well, lights off"):
        assert matcher.match(words) == (True, "lights off"), words
    assert matcher.match("The kitchen lights are off") == (False, "The kitchen lights are off")
    assert heard("I tackled the well") == "I tackled the well"


def test_speech_to_text_that_is_not_installed_reads_as_off(monkeypatch):
    import importlib.util

    from basil.voice import stt

    monkeypatch.setattr(stt, "_faster_whisper_loads", lambda: False)
    monkeypatch.setattr(importlib.util, "find_spec", lambda name, *a, **k: None)
    assert isinstance(build_stt("faster-whisper", "base.en", "cpu"), NullSTT)


def test_the_phone_stream_and_the_html_pages_say_the_public_name() -> None:
    src = (Path(__file__).resolve().parent.parent / "basil" / "server.py").read_text(encoding="utf-8")
    assert "json.dumps(said(obj))" in src and "text=said(page)" in src and "<h1>{NAME} is running</h1>" in src


def test_the_program_says_no_old_name_that_nothing_renames() -> None:
    import ast

    import basil
    from basil.companion import host

    assert not hasattr(basil, "NAME") and not hasattr(basil, "PRONUNCIATION")  # brand.py is the one place
    assert host.ASK.startswith(f"You are {NAME},") and INTERNAL not in host.EXPLAIN + host.REPLY
    main = Path(basil.__file__).with_name("__main__.py").read_text(encoding="utf-8")
    raw = [text.value for call in ast.walk(ast.parse(main)) if isinstance(call, ast.Call)
           and getattr(call.func, "id", "") == "print" and not isinstance(call.args[0] if call.args else None, ast.Call)
           for text in ast.walk(call) if isinstance(text, ast.Constant) and INTERNAL in str(text.value)]
    assert raw == []  # a console line is not renamed on its way out


def test_a_mail_to_someone_of_that_name_keeps_their_name() -> None:
    """A reply drafted as "Hi Basil," showed "Hi Tactwell," and went out as shown."""
    import json

    mail = {"to": f"{INTERNAL} Hume <b@example.com>", "draft": f'Hi {INTERNAL},\n"Yes" to noon.', "note": f"{INTERNAL} wrote this."}
    right = {**mail, "note": f"{NAME} wrote this."}
    assert said(mail) == right and json.loads(said(json.dumps(mail).encode())) == right
