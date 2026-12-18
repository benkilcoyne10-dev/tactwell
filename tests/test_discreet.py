"""Discreet mode: on the phone Basil answers in text only until the user says they can talk."""
from __future__ import annotations

import io
import wave

from basil.cos.discreet import SILENCE, Discreet
from basil.push import PushService


async def test_voice_switches_it_and_only_the_user(db, bus, recorder):
    d = Discreet(db, bus)
    assert await d.instant("discreet mode", False) is None and not d.active
    for phrase in ("discreet mode", "go discreet", "I'm in public", "text only"):
        assert (await d.instant(phrase, True))[1] == "discreet_on", phrase
    assert d.active and recorder.of("discreet.changed")
    assert Discreet(db).active  # holds through a restart, with no time limit
    for phrase in ("you can talk now", "discreet mode off"):
        await d.set(True, "hud")
        assert (await d.instant(phrase, True))[1] == "discreet_off" and not d.active, phrase
    assert await d.instant("can you talk to me about lacrosse", True) is None
    assert not (await d.set(True, "autonomy"))["ok"] and not d.active


def test_silence_is_a_clip_the_phone_app_counts():
    with wave.open(io.BytesIO(SILENCE), "rb") as w:
        assert w.getnframes() and not any(w.readframes(w.getnframes()))
    assert len(SILENCE) > 44  # the app plays (and counts) only clips longer than a bare header


async def test_push_can_reach_the_phone_only(db, tmp_path, monkeypatch):
    push = PushService(db, tmp_path)
    sent: list[str] = []
    monkeypatch.setattr(push, "_send_one", lambda sub, payload, ttl=0: sent.append(sub["endpoint"]) or 201)
    for name, label in (("phone", "Android phone"), ("pc", "Browser")):
        push.subscribe({"endpoint": f"https://x/{name}", "keys": {"a": "b"}}, label)
    assert await push.send("Basil", "hi", labels=("Android phone", "iPhone")) == 1
    assert sent == ["https://x/phone"]
