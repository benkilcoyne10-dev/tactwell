"""The faster first sound benchmark (scripts/first_sound_bench.py): 40 scripted voice turns through the app's real
local mind against a stand-in model server, counted with a stand-in tokenizer. With the switch on or off, the stand-in
model must give the same answers and call the same tools (it calls a tool only when the request offers it), and the
counts must add up."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import first_sound_bench as bench  # noqa: E402
import first_sound_count as count  # noqa: E402


def test_the_counter_checks_itself() -> None:
    assert count.selftest() == 0


@pytest.fixture(scope="module")
def runs() -> dict:
    import asyncio

    return {on: asyncio.run(bench.run(on)) for on in (False, True)}


def test_the_same_answers_and_tool_calls_with_the_switch_on(runs) -> None:  # type: ignore[no-untyped-def]
    off, on = runs[False]["answers"], runs[True]["answers"]
    assert len(off) == len(bench.TURNS) == 40
    assert on == off
    # and the stand-in model did what the script says on every turn: the right tool, the scripted answer
    for (said, tool, _, answer), got in zip(bench.TURNS, off):
        assert got["said"] == said and got["tools"] == ([tool] if tool else []), said
        assert got["text"].startswith(answer), said


def test_every_prompt_token_is_read_or_reused(runs) -> None:  # type: ignore[no-untyped-def]
    for res in runs.values():
        rows = bench.counted(res)
        assert rows and all(r["read"] + r["reused"] == r["prompt"] and r["read"] >= 1 for r in rows)
        turns = bench.per_turn(rows, len(bench.TURNS))
        assert all(t["first_after"] > 0 for t in turns)
