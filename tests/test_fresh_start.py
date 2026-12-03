from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from basil.cos.fresh_start import DailyMove, FreshStart, home_occupation_check
from basil.protocols import is_next_move_request

PLAN = """
moved_in: 2026-12-01
phases: [Move-in week, First 60 days, Launch]
items:
  - {key: usps, phase: Move-in week, title: Forward your mail, first_action: Open the USPS site, minutes: 10}
  - {key: license, phase: First 60 days, title: Get a Franklin driver license, first_action: Pack the envelope,
     due: 2027-01-29}
  - {key: clerk, phase: First 60 days, title: Ask the clerk about filing, first_action: Call the district,
     due: 2026-11-30}
  - {key: llc, phase: Launch, title: File the LLC, first_action: Open the DFI form}
  - {phase: Launch, title: no key so ignored}
"""


@pytest.fixture
def fresh(tmp_path: Path, db, bus) -> FreshStart:
    path = tmp_path / "fresh.yaml"
    path.write_text(PLAN, encoding="utf-8")
    return FreshStart(path, db, bus, today_fn=lambda: date(2026, 11, 26), time_fn=lambda: 1000.0)


def test_plan_file_is_parsed_once_and_reread_when_edited(fresh: FreshStart, monkeypatch) -> None:
    import basil.cos.fresh_start as mod

    calls = []
    real = mod.yaml.load
    monkeypatch.setattr(mod.yaml, "load", lambda *a, **k: calls.append(1) or real(*a, **k))
    fresh.snapshot()
    fresh.snapshot()
    assert len(calls) == 1  # one parse serves every lookup until the file changes
    fresh.path.write_text(PLAN + "  - {key: bank, phase: Launch, title: Open the business account}\n", encoding="utf-8")
    assert fresh.find("bank")["title"] == "Open the business account" and len(calls) == 2
    fresh.path.unlink()
    assert fresh.items() == []


def test_garage_gym_math_matches_rib_mountain_rule() -> None:
    whole = home_occupation_check(484)  # a 22 x 22 two-car garage, all gym
    assert whole["limit_sqft"] == 373.0 and not whole["fits"]
    assert whole["over_by_sqft"] == 111.0 and "$300" in whole["verdict"]
    zone = home_occupation_check(484, gym_sqft=360)
    assert zone["fits"] and "No permit" in zone["verdict"]
    assert home_occupation_check(336)["fits"]  # the break-even garage size for a 1,008 sq ft house
    with pytest.raises(ValueError):
        home_occupation_check(0)


async def test_next_puts_due_soon_first_then_phase_order(fresh: FreshStart, recorder) -> None:
    assert fresh.available
    assert [i["key"] for i in fresh.items()] == ["usps", "license", "clerk", "llc"]
    assert fresh.next()["key"] == "clerk"  # due in 4 days beats the phase order
    await fresh.mark("clerk", "done")
    assert fresh.next()["key"] == "usps"
    assert fresh.progress() == {"done": 1, "skipped": 0, "total": 4, "open": 3, "overdue": 0}
    assert recorder.of("freshstart.changed")[-1]["next"]["key"] == "usps"


async def test_mark_by_words_and_undo(fresh: FreshStart) -> None:
    item = await fresh.mark("got my franklin license", "done")
    assert item["key"] == "license" and item["status"] == "done"
    await fresh.mark("license", "todo")
    assert fresh.find("license")["status"] == "todo"
    with pytest.raises(KeyError):
        await fresh.mark("zzz qqq", "done")
    with pytest.raises(ValueError):
        await fresh.mark("license", "maybe")


async def test_progress_survives_rewording(fresh: FreshStart) -> None:
    await fresh.mark("usps", "done")
    fresh.path.write_text(PLAN.replace("Forward your mail", "Forward ALL the mail"), encoding="utf-8")
    item = fresh.find("usps")
    assert item["title"] == "Forward ALL the mail" and item["status"] == "done"


def test_words_for_briefing_status_and_context(fresh: FreshStart) -> None:
    assert fresh.briefing_data()["next"]["first_action"] == "Call the district"
    assert fresh.one_liner().startswith("Fresh start 0 of 4 done, next: ask the clerk")
    assert "first move: Call the district" in fresh.context_line()
    snap = fresh.snapshot()
    assert snap["days_in"] == -5 and snap["phases"] == ["Move-in week", "First 60 days", "Launch"]


def test_missing_plan_is_quiet(tmp_path: Path, db) -> None:
    empty = FreshStart(tmp_path / "nope.yaml", db)
    assert not empty.available and empty.next() is None
    assert empty.one_liner() == "" and empty.context_line() == "" and empty.briefing_data() is None


class FakeNotifier:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str]] = []

    async def notify(self, kind: str, text: str, **_: object) -> dict:
        self.sent.append((kind, text))
        return {}


async def test_daily_move_fires_once_a_day(fresh: FreshStart, clock, db) -> None:
    notifier = FakeNotifier()
    move = DailyMove(fresh, notifier, clock, db, at="09:30")  # clock is frozen at 10:00
    assert move.due()
    text = await move.run()
    assert text.startswith("Next step: Ask the clerk about filing.") and "Due in 4 days" in text
    assert notifier.sent == [("fresh_start", text)]
    assert not move.due()
    assert not DailyMove(fresh, notifier, clock, db, at="11:00").due()


def test_next_move_phrases() -> None:
    assert is_next_move_request("What's next?")
    assert is_next_move_request("Basil, what's next")
    assert not is_next_move_request("what's next on the calendar for Friday")


def test_a_shared_filler_word_is_not_the_step() -> None:
    from basil.cos.fresh_start import _real_words

    water = _real_words("water_name Put the water bill in your name")
    assert not _real_words("change the locks") & water and not _real_words("forward the mail") & water
    assert _real_words("I got my license") == {"license"}
