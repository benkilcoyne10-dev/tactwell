"""The read-only instant answers behind the morning demos: private to the user, honest when empty, and write nothing."""
from __future__ import annotations

from basil.app import BasilApp
from tests.conftest import FakeAnthropic


async def test_private_honest_and_read_only(settings, clock):
    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    try:
        ask = basil.instant.answer
        assert await ask("Basil, how am I doing with my family?", False) is None
        assert (await ask("Basil, show me my operating manual", True)).startswith("Your operating manual")
        await basil.board.add("Call the clerk", due="2026-11-20")
        said = await ask("Basil, clean slate.", True)
        assert "apply the clean slate" in said and basil.board.list()[0]["due"] == "2026-11-20"
        assert "November" in await ask("Basil, write me November's letter", True)
        assert basil.letters.months() == []  # a month still running is never saved, so Dec 1 still writes it
        assert await ask("Basil, how's the pizza going?", True) is None
        assert await ask("Basil, clean slate the garage", True) is None
    finally:
        await basil.stop()
