"""All of the faster first sound at once (BASIL_FAST_FIRST_SOUND), over the benchmark's 40 scripted voice turns: the
prompt's start is byte for byte the same on every turn, it is read while the person talks, a tool's second step reads little,
and the words reach the voice while the reply is still being written."""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import pytest

from basil.brain import prune
from basil.brain.engine import Conversation
from basil.brain.local_engine import LocalEngine
from basil.events import EventBus
from basil.skills.registry import ToolContext
from tests.first_sound_fakes import MODEL, FakeOllama, registry, user

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import first_sound_bench as bench  # noqa: E402


@pytest.fixture(scope="module")
def runs() -> dict:
    return {on: asyncio.run(bench.run(on)) for on in (False, True)}


def test_the_start_is_the_same_on_every_turn_and_read_ahead(runs) -> None:  # type: ignore[no-untyped-def]
    reqs = runs[True]["requests"]
    firsts = {}
    for r in reqs:
        if r["kind"] == "turn" and r["turn"] not in firsts:
            firsts[r["turn"]] = r["body"]
    assert len(firsts) == 40
    fixed = len([n for n in prune.CORE if n != "confirm_action"]) + 1  # confirm_action is never offered locally
    starts = {json.dumps([b["messages"][0], b["tools"][:fixed]]) for b in firsts.values()}
    assert len(starts) == 1
    ahead = [r for r in reqs if r["kind"] == "prefill"]
    assert len(ahead) == 40 and all(json.dumps([r["body"]["messages"][0], r["body"]["tools"][:fixed]]) in starts
                                    for r in ahead)
    assert not [r for r in runs[False]["requests"] if r["kind"] == "prefill"]


def test_fewer_tokens_are_read_after_he_stops(runs) -> None:  # type: ignore[no-untyped-def]
    off, on = (bench.summary(bench.per_turn(bench.counted(runs[k]), 40)) for k in (False, True))
    assert on["first_after_p50"] < off["first_after_p50"]
    assert on["later_steps_total"] < off["later_steps_total"] / 4
    assert runs[True]["answers"] == runs[False]["answers"]


async def test_the_first_sentence_reaches_the_voice_before_the_reply_ends(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setenv("BASIL_FAST_FIRST_SOUND", "1")
    reply = "The kitchen light is on. It was off a minute ago, and the rest of the house is as you left it."
    fake = FakeOllama(lambda body: {"role": "assistant", "content": reply})
    bus = EventBus()
    heard: list[str] = []
    seen_when: list[int] = []
    sent = {"lines": 0}
    bus.subscribe("brain.text", lambda e: (heard.append(e.data["delta"]), seen_when.append(sent["lines"])))
    fake.on_line = lambda line: sent.__setitem__("lines", sent["lines"] + 1)
    eng = LocalEngine(bus, registry(), "http://127.0.0.1:11434/v1", MODEL, lambda: "You are Basil.",
                      session_factory=fake)
    convo = Conversation("voice:office", messages=[user("Is the kitchen light on?", "now: Monday")])
    await eng.turn(convo, ToolContext(session="voice:office", source="voice", user_text="Is the kitchen light on?"),
                   voice=True)
    total = sent["lines"]
    first_sentence_at = next(n for i, n in enumerate(seen_when) if "on." in "".join(heard[:i + 1]))
    assert first_sentence_at < total - 5  # handed over while most of the reply was still to come
    assert "".join(heard) == reply
