"""Every "- Try:" phrase in the last two weeks of CHANGELOG_AUTO.md still gets an instant answer, no model.

The morning reveal runs these as live demos. A phrase that fails here stopped working: fix the router, or take
the phrase out of its changelog entry."""
from __future__ import annotations

import re
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest

from basil.app import BasilApp, has_private
from basil.flags import OFF_IN_FRESH_STORE
from tests.conftest import FakeAnthropic

LOG = Path(__file__).resolve().parent.parent / "CHANGELOG_AUTO.md"
if not LOG.exists():
    pytest.skip("this copy ships without CHANGELOG_AUTO.md", allow_module_level=True)
# instant only with something no test has: the user's Spotify signed in, or a fetched forecast (the settings here have
# no location), or door sensors (the simulator has locks only). tests/test_spotify*.py, tests/test_weather_instant.py
# and tests/test_instant.py cover those routes. "Where did I park" needs a saved spot (tests/test_instant_parked.py)
NEEDS_LIVE = re.compile(r"play my .+ playlist|what's playing|what's the weather|is anything open|where did i park", re.I)


def try_phrases(text: str, days: int = 14) -> list[str]:
    """The spoken phrases to demo: a Try line that opens with a quote. "Hey Basil …" lines are tests of the
    microphones, and unquoted lines are things to tap, so neither is a typed demo."""
    found: list[tuple[date, str]] = []
    day = None
    for line in text.splitlines():
        heading = re.match(r"### (\d{4}-\d\d-\d\d) ", line)
        if heading:
            day = date.fromisoformat(heading.group(1))
            continue
        quoted = re.match(r'\s*- Try:\s*"([^"]+)"', line)
        if day and quoted and not quoted.group(1).startswith("Hey Basil"):
            found.append((day, quoted.group(1)))
    if not found:
        return []
    since = max(d for d, _ in found) - timedelta(days=days)
    return list(dict.fromkeys(p for d, p in found if d >= since))


# surround and Bluetooth drive Windows itself; elsewhere there is nothing to answer them from
WINDOWS_ONLY = re.compile(r"surround|bluetooth", re.I)


def test_reading_the_try_lines():
    log = ('    - Try: "Basil, …" (the format note, above every entry)\n'
           '### 2026-11-29 10:00 · BUILD · A (a) · shipped\n- Try: "Basil, house." (read-only)\n'
           '- Try: "Hey Basil, what time is it?" at the tablet\n- Try: open Plan\n'
           '### 2026-11-01 10:00 · BUILD · B (b) · shipped\n- Try: "Basil, old one"\n')
    assert try_phrases(log) == ["Basil, house."]


PROJECT = re.compile(r"project|leading indicators|garden club|talk prep|plan room|signatures", re.I)


async def test_every_try_phrase_is_still_instant(settings, clock):
    phrases = [p for p in try_phrases(LOG.read_text(encoding="utf-8")) if not NEEDS_LIVE.search(p)
               and (has_private() or not PROJECT.search(p)) and (sys.platform == "win32" or not WINDOWS_ONLY.search(p))]
    assert phrases
    client = FakeAnthropic()
    basil = BasilApp(settings, client, clock=clock, background=False, mcp_config={})
    for flag in OFF_IN_FRESH_STORE:  # these start off in a new store; the phrases only work once the user turns them on
        basil.flags.set(flag, True)
    await basil.start()
    try:
        fell_through = []
        for phrase in phrases:
            reply = await basil.chat(phrase, session="zz-test-try", source="voice")
            if not reply.get("protocol"):
                fell_through.append(phrase)
        assert not fell_through, "these Try phrases no longer answer without a model: " + " | ".join(fell_through)
    finally:
        await basil.stop()
