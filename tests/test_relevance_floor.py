"""Relevance floor: an unasked, model-written line that names nothing the user can't see themselves is dropped and logged
next to the nag tripwire's list. All lines are made up."""
from __future__ import annotations

import pytest

from basil import nagfilter
from basil.cos.checkins import Notifier


@pytest.mark.parametrize("line", [
    "Have a great afternoon.",
    "Just checking in on you.",
    "Hope everything is going well.",
    "",
])
def test_generic_lines_score_under_the_floor(line: str) -> None:
    assert nagfilter.relevance(line) < nagfilter.FLOOR


@pytest.mark.parametrize("line", [
    "Your flight to Denver moves to 6:40 PM.",
    "Rain starts around 4 PM, so the long run is better before noon.",
    "The Hartley invoice is overdue.",
    "Sam's train arrives Friday.",
    "Heads up: 28 degrees tonight.",
])
def test_specific_lines_clear_the_floor(line: str) -> None:
    assert nagfilter.relevance(line) >= nagfilter.FLOOR


def test_the_floor_is_pinned() -> None:
    assert nagfilter.FLOOR == 0.3  # raising it quietly drops real lines; change it on purpose, with the tests above


def test_a_dropped_line_is_logged_next_to_the_nag_list() -> None:
    nagfilter.recent_low.clear()
    assert nagfilter.below_floor("Hope everything is going well.", "scout") is True
    assert nagfilter.recent_low[-1]["where"] == "scout" and nagfilter.recent_low[-1]["score"] < nagfilter.FLOOR
    assert nagfilter.below_floor("Your flight moves to 6:40 PM.", "scout") is False
    assert len(nagfilter.recent_low) == 1


async def test_notify_drops_a_vague_checkin_but_not_a_specific_one_or_one_the_user_asked_for(db) -> None:
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from basil.clock import Clock
    from basil.events import EventBus

    clock = Clock("America/Chicago")
    clock.freeze(datetime(2026, 12, 15, 12, 0, tzinfo=ZoneInfo("America/Chicago")))
    n = Notifier(db, EventBus(), clock)
    vague = await n.notify("scout", "Hope everything is going well.", speak=False)
    assert vague.get("dropped") is True
    asked = await n.notify("scout", "Hope everything is going well.", speak=False, manual=True)
    assert not asked.get("dropped")
    specific = await n.notify("scout", "Your flight to Denver moves to 6:40 PM.", speak=False)
    assert not specific.get("dropped")
    other = await n.notify("anomaly", "Hope everything is going well.", speak=False)  # not a floored kind
    assert not other.get("dropped")