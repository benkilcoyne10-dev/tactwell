"""A PIN, typed or said, reaches the confirmation and nothing else: not a voice transcript event, not the local
engine's tool events, not history rows kept before history was masked (a 0.1.6 database), on any screen."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from basil.brain.engine import Conversation
from basil.brain.local_engine import LocalEngine
from basil.cos.thread import Thread
from basil.db import Database
from basil.events import EventBus
from basil.memory.convo_search import ConversationSearch
from basil.memory.store import MemoryStore
from basil.security import ConfirmationManager, hash_pin, hide_pin
from basil.skills.registry import Tool, ToolContext, ToolRegistry, obj_schema
from basil.voice.audio import pcm_to_wav
from tests.conftest import Recorder
from tests.test_local_engine import FakeModelServer, words
from tests.test_voice import FakeSTT, make

PIN = "482193"
SAID = ("four eight two one nine three", "4 8 2 1 9 3", "482193")


@pytest.mark.parametrize("text", [
    "confirm code four eight two one nine three", "ok confirm 482193 please", "confirm pin 4 8 2 1 9 3",
    "my passcode is four eight two one nine three, thanks"])
def test_the_pin_is_hidden_in_every_form_it_is_accepted(text: str) -> None:
    shown = hide_pin(text, hash_pin(PIN))
    assert "••••" in shown and not any(s in shown for s in SAID)


def test_other_numbers_are_kept() -> None:
    assert hide_pin("pay 1999 dollars by 2026, code 111111", hash_pin(PIN)) == "pay 1999 dollars by 2026, code 111111"


@pytest.mark.asyncio
async def test_a_spoken_pin_confirms_and_no_screen_hears_it(bus) -> None:  # type: ignore[no-untyped-def]
    rec, ran = Recorder(bus), []
    pinned = ConfirmationManager(pin_hash=hash_pin(PIN))

    async def unlock() -> dict[str, Any]:
        ran.append("unlocked")
        return {"ok": True}

    pinned.request("lock", "unlock the front door", {"door": "front"}, unlock, turn_id=0, session="voice:kitchen")
    pipe, _, _ = make(bus, stt=FakeSTT("confirm code four eight two one nine three"), pin_hash=hash_pin(PIN),
                      confirmations=pinned)
    await pipe.handle_audio(pcm_to_wav(np.zeros(1600)), room="kitchen")
    assert ran == ["unlocked"]  # the confirmation heard the PIN
    shown = rec.of("voice.transcript")[0]["text"]
    assert shown == "confirm code ••••" and not any(s in json.dumps(rec.events, default=str, ensure_ascii=False) for s in SAID)


def test_the_servers_transcripts_go_through_the_same_mask() -> None:
    src = (Path(__file__).resolve().parents[1] / "basil" / "server.py").read_text(encoding="utf-8")
    publishes = [line for line in src.splitlines() if '"voice.transcript"' in line]
    assert publishes and all("basil.voice.shown(heard)" in line for line in publishes)


@pytest.mark.asyncio
async def test_the_local_engine_passes_the_pin_on_and_shows_dots() -> None:
    bus, got, events = EventBus(), [], []
    bus.subscribe("brain.tool_call", lambda e: events.append(e.data))
    reg = ToolRegistry()

    async def check(a: dict[str, Any], c: Any) -> Any:
        got.append(a["pin"])
        return {"ok": True}

    # any offered tool that takes a PIN (a private build can offer confirm_action back)
    reg.register(Tool("set_reminder", "Set a reminder.", obj_schema({"text": {"type": "string"}, "pin": {"type": "string"}}),
                      check))
    reply = [{"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "call_0", "type": "function", "function": {
        "name": "set_reminder", "arguments": json.dumps({"text": "door", "pin": PIN})}}]}}]}]
    text = f"remind me about the door, code {PIN}"
    convo = Conversation("console", messages=[{"role": "user", "content": [{"type": "text", "text": text}]}])
    async with FakeModelServer([reply, words("Checked.")]) as fake:
        eng = LocalEngine(bus, reg, fake.url, "gpt-oss:20b", lambda: "You are the assistant.")
        eng.offline_fn = lambda: True
        out = await eng.turn(convo, ToolContext(session="console", source="console", user_text=text), voice=False)
    assert got == [PIN]
    masked = {"text": "door", "pin": "••••"}
    assert events[0]["input"] == masked and out["tool_calls"][0]["input"] == masked


def test_history_kept_before_masking_is_shown_masked_and_left_as_it_was() -> None:
    db = Database(":memory:")
    # what a 0.1.6 install wrote: the words as typed
    for session, text in (("console", f"confirm, {PIN}"), ("voice:kitchen", "confirm pin 4 8 2 1 9 3")):
        db.execute("INSERT INTO episodes(ts, session, role, content, meta) VALUES(?,?,?,?,?)",
                   (1000.0, session, "user", text, "{}"))
    shown = json.dumps(MemoryStore(db).recent_episodes(10), ensure_ascii=False)
    shown += json.dumps(Thread(db, None, time_fn=lambda: 2000.0).recent(hours=1, limit=10), ensure_ascii=False)
    search = ConversationSearch(db, time_fn=lambda: 2000.0)
    shown += json.dumps(search.search("confirm", 5, 365), ensure_ascii=False)
    assert "••••" in shown and not any(s in shown for s in SAID)
    kept = [r["content"] for r in db.query("SELECT content FROM episodes ORDER BY id")]
    assert kept == [f"confirm, {PIN}", "confirm pin 4 8 2 1 9 3"]  # nothing rewritten without a backup
