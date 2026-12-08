"""The clock and the house come fresh each turn, never from old turns (Dec 7, fix list item 6).

Dec 7: Basil said "night mode" at 1 PM and repeated the front-door warning on unrelated asks. Every turn's context
(its time, its house with the door open) stayed in the history, so the model read the time of day and the open door
off old turns. Now each turn gets one fresh clock line (time, part of day, where Basil heard it, house mode), the
context of earlier turns is dropped from the history, and the house is there to answer from, not to bring up.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

import pytest

from basil.brain.engine import Brain
from basil.clockline import clock_line, part_of_day
from basil.skills.registry import ToolRegistry
from tests.conftest import FakeAnthropic, text_message


@pytest.mark.parametrize("hour,part", [(5, "early morning"), (8, "morning"), (12, "midday"), (13, "afternoon"),
                                       (17, "evening"), (21, "night"), (23, "night"), (2, "night")])
def test_part_of_day(hour: int, part: str) -> None:
    assert part_of_day(hour) == part


def test_the_clock_line_says_the_time_in_plain_words() -> None:
    line = clock_line(datetime(2026, 12, 7, 13, 5), station="the office", mode="home")
    assert "Monday, December 7, 2026, 1:05 PM" in line and "afternoon" in line
    assert "heard at the office" in line and "house mode: home" in line
    assert "never from earlier turns" in line


def _context_text(request: dict[str, Any]) -> str:
    out = []
    for m in request["messages"]:
        content = m.get("content")
        if isinstance(content, str):
            out.append(content)
        else:
            out.extend(b.get("text", "") for b in content if isinstance(b, dict))
    out.append(str(request.get("system", "")))
    return "\n".join(out)


async def test_only_this_turns_context_reaches_the_model(settings, bus) -> None:  # type: ignore[no-untyped-def]
    claude = FakeAnthropic(script=[text_message("Hi."), text_message("Sure."), text_message("Okay.")])
    b = Brain(settings, ToolRegistry(), bus, client=claude)
    turn = {"n": 0}

    async def context(text: str, source: str, room: Any) -> str:
        turn["n"] += 1
        return f"now: turn-{turn['n']}-clock\nhouse: front door OPEN at turn {turn['n']}"

    b.context_fn = context
    await b.ask("hello", session="s", source="chat")
    await b.ask("what's 2 plus 2", session="s", source="chat")
    await b.ask("thanks", session="s", source="chat")
    sent = _context_text(claude.stream_calls[-1])
    assert "turn-3-clock" in sent
    assert "turn-1-clock" not in sent and "turn-2-clock" not in sent  # old clocks never reach the model
    assert "OPEN at turn 1" not in sent and "OPEN at turn 2" not in sent  # nor old house states
    words = [m for m in b.conversation("s").messages if m["role"] == "user"]
    assert any("what's 2 plus 2" in str(m["content"]) for m in words)  # the user's own words stay


async def test_the_house_is_for_answering_not_for_bringing_up(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from basil.app import BasilApp

    app = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await app.start()
    try:
        ctx = await app._context("what's 2 plus 2", "voice", "living_room")
        assert "clock:" in ctx and "never from earlier turns" in ctx
        assert "don't bring up" in ctx.lower()
    finally:
        await app.stop()
