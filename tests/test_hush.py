"""A time-boxed, strict mute ("don't mention homework anywhere until Sunday"): what it keeps out, and that it
lifts on its own with its rule."""
from __future__ import annotations

import json
from datetime import datetime
from zoneinfo import ZoneInfo

from basil.app import BasilApp
from basil.cos import mutes
from basil.skills.registry import ToolContext
from tests.conftest import FakeAnthropic

CHI = ZoneInfo("America/Chicago")
SUNDAY = "2026-11-29T08:00"


def test_hush_drops_only_the_sentences_about_the_topic() -> None:
    hushed = [{"id": "kind:coursework", "type": "kind", "label": "coursework", "strict": True}]
    text = "Snow tonight after 9. Your ENGL 1711 essay is due Sunday. The Frontier email came in."
    assert mutes.hush(text, hushed) == "Snow tonight after 9. The Frontier email came in."
    assert mutes.hush("Quiz 4 opens tomorrow.", hushed) == ""
    assert mutes.hush("Homework can wait.", hushed) == ""
    assert mutes.hush("The school board filing is due Jan 5.", hushed) == "The school board filing is due Jan 5."
    plain = [{"id": "kind:coursework", "type": "kind", "label": "coursework"}]  # a plain mute: heads-up only
    assert mutes.hush(text, plain) == text


def test_rule_words_and_describe() -> None:
    until = datetime(2026, 11, 29, 8, 0, tzinfo=CHI)
    words = mutes.rule_words("coursework", True, until, anywhere=True)
    assert words.startswith("Don't mention coursework or homework") and "not even that it's there" in words
    assert "until Sunday, Nov 29, 8:00 AM" in words
    assert mutes.rule_words("weather", True) == "Don't tell me about weather"
    m = {"label": "coursework", "until": until.isoformat()}
    assert mutes.describe(m).endswith("until Sunday, Nov 29, 8:00 AM")
    assert mutes.expired(m, datetime(2026, 11, 29, 8, 0, tzinfo=CHI))
    assert not mutes.expired(m, datetime(2026, 11, 28, 23, 0, tzinfo=CHI))


async def test_no_homework_anywhere_until_sunday_then_it_lifts(settings, clock) -> None:  # type: ignore[no-untyped-def]
    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    try:
        chat = ToolContext(source="chat")
        out = json.loads((await basil.registry.execute(
            "mute_heads_up", {"which": "homework", "until": SUNDAY, "anywhere": True}, chat)).content)
        assert out["muted"] == "coursework" and out["anywhere"] is True and out["until"].startswith(SUNDAY)
        assert basil.coursework.quiet
        rule_id = basil.headsup.muted()[0]["rule_id"]
        store = basil.headsup.learning.store
        assert "until Sunday, Nov 29" in store.get(int(rule_id))["content"]

        mixed = await basil.notifier.notify("heads_up", "Snow tonight after 9. Your essay is due Sunday.", speak=False)
        assert mixed["text"] == "Snow tonight after 9."
        gone = await basil.notifier.notify("heads_up", "Quiz 4 opens tomorrow.", speak=False)
        assert gone.get("dropped") is True
        asked = await basil.notifier.notify("checkin", "Your essay is due Sunday.", speak=False, manual=True)
        assert asked["text"] == "Your essay is due Sunday."  # what he asked for himself still comes through
        own = await basil.notifier.notify("reminder", "Start the essay", speak=False)
        assert own["text"] == "Start the essay"  # his own reminders are his words
        assert "leave them out" in basil.staff.system_prompt(basil.staff.roster.get("sage"))

        # bad input is refused, not guessed
        bad = json.loads((await basil.registry.execute(
            "mute_heads_up", {"which": "homework", "until": "next sunday-ish"}, chat)).content)
        assert "until is a local date" in bad["error"]

        clock.freeze(datetime(2026, 11, 29, 8, 1, tzinfo=CHI))  # Sunday morning: it lifts on its own
        assert basil.headsup.muted() == [] and not basil.coursework.quiet
        assert (store.get(int(rule_id)) or {}).get("status") != "active"
        back = await basil.notifier.notify("heads_up", "Your essay is due tonight.", speak=False)
        assert back["text"] == "Your essay is due tonight."
    finally:
        await basil.stop()


async def test_a_hush_rides_on_top_of_a_standing_mute(settings, clock) -> None:  # type: ignore[no-untyped-def]
    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    try:
        basil.headsup.mute("coursework")
        assert not basil.coursework.quiet  # a plain mute only keeps the heads-ups quiet
        until = datetime(2026, 11, 29, 8, 0, tzinfo=CHI)
        hush = basil.headsup.mute("homework", until=until, anywhere=True)
        assert hush.get("strict") and not hush.get("already")
        assert {m["id"] for m in basil.headsup.muted()} == {"kind:coursework", "hush:coursework"}
        assert basil.coursework.quiet
        assert basil.headsup.mute("homework", until=until, anywhere=True).get("already")
        clock.freeze(datetime(2026, 11, 29, 9, 0, tzinfo=CHI))  # the hush lifts; his standing mute stays
        assert [m["id"] for m in basil.headsup.muted()] == ["kind:coursework"] and not basil.coursework.quiet
    finally:
        await basil.stop()
