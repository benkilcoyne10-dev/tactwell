""""What's new since the brief?" after a brief the same day, through the app's instant answers (BASIL issue 1,
Dec 13 review): the brief's answer must reach the person, not a ValueError from the instant router."""
from __future__ import annotations

from typing import Any

from basil.app import BasilApp
from tests.conftest import FakeAnthropic


async def test_whats_new_since_the_brief_answers_in_code(settings, clock) -> None:  # type: ignore[no-untyped-def]
    app = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})

    async def gather() -> dict[str, Any]:
        return {}

    app.briefing.said_today = lambda: {"calendar": []}  # a brief was given earlier today
    app.briefing.gather = gather
    app.briefing.changes = lambda data, said: "Nothing's changed since the brief."
    assert await app.instant.answer("what's new since the brief?", True) == "Nothing's changed since the brief."
    app.briefing.said_today = lambda: None  # no brief yet today: the model takes it
    assert await app.instant.answer("what's new since the brief?", True) is None
