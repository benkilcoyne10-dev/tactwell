"""Default to silence: one pass of heads-up says at most three urgent lines, each line once, never again until the
facts change (a new key), and a restart in the middle never repeats what was already said.
Research: hud/research/gemini-dr-2026-12-14-tactwell-02-build-plan.md, item 10. All items here are made up."""
from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from basil.clock import Clock
from basil.cos.headsup import MAX_PER_TICK, HeadsUp

CHI = ZoneInfo("America/Chicago")


class Said:
    def __init__(self) -> None:
        self.lines: list[str] = []

    async def notify(self, kind: str, text: str, *a, **k) -> None:  # noqa: ANN002, ANN003
        self.lines.append(text)


def make(db, keys: list[str]) -> tuple[HeadsUp, Said, list[dict]]:
    clock = Clock("America/Chicago")
    clock.freeze(datetime(2026, 12, 15, 10, 0, tzinfo=CHI))
    said = Said()
    hu = HeadsUp(clock, db, None, None, None, notifier=said)
    items = [{"key": k, "kind": "deadline", "text": f"thing {k}", "urgent": True} for k in keys]

    async def fake_items() -> list[dict]:
        return items

    hu.items = fake_items  # type: ignore[method-assign]
    return hu, said, items


def test_the_cap_is_three() -> None:
    assert MAX_PER_TICK <= 3


async def test_a_pass_says_at_most_three_and_the_rest_wait(db) -> None:
    hu, said, _ = make(db, [f"k{i}" for i in range(5)])
    assert len(await hu.tick()) == MAX_PER_TICK
    assert len(await hu.tick()) == 5 - MAX_PER_TICK  # the two left over go out next pass
    assert await hu.tick() == []  # then silence
    assert len(said.lines) == 5 and len(set(said.lines)) == 5


async def test_nothing_repeats_until_the_key_changes(db) -> None:
    hu, said, items = make(db, ["flight-1"])
    await hu.tick()
    await hu.tick()
    assert len(said.lines) == 1
    items.append({"key": "flight-2", "kind": "deadline", "text": "thing flight-2", "urgent": True})
    await hu.tick()
    assert len(said.lines) == 2


async def test_a_restart_never_repeats_what_was_said(db) -> None:
    hu, said, _ = make(db, ["a", "b"])
    await hu.tick()
    hu2, said2, _ = make(db, ["a", "b"])  # a fresh object on the same database, as after a restart
    assert await hu2.tick() == [] and said2.lines == []


async def test_non_urgent_items_stay_quiet(db) -> None:
    hu, said, items = make(db, ["a"])
    items[0]["urgent"] = False
    assert await hu.tick() == [] and said.lines == []


async def test_a_said_line_stays_said_past_three_days_while_its_facts_stand(db) -> None:
    hu, said, items = make(db, ["flight-1"])
    await hu.tick()
    for day in range(1, 6):  # five days of passes, the item still urgent: never said again
        hu.clock.freeze(datetime(2026, 12, 15 + day, 10, 0, tzinfo=CHI))
        assert await hu.tick() == []
    assert len(said.lines) == 1


async def test_a_resolved_line_is_forgotten_after_three_days_and_can_speak_again(db) -> None:
    hu, said, items = make(db, ["flight-1"])
    await hu.tick()
    gone = items.copy()
    items.clear()  # resolved
    hu.clock.freeze(datetime(2026, 12, 16, 10, 0, tzinfo=CHI))
    await hu.tick()
    hu.clock.freeze(datetime(2026, 12, 20, 10, 0, tzinfo=CHI))  # four days after it was last urgent
    items.extend(gone)  # back with the same key
    assert await hu.tick() == ["flight-1"] and len(said.lines) == 2


async def test_a_short_gap_does_not_make_it_repeat(db) -> None:
    hu, said, items = make(db, ["flight-1"])
    await hu.tick()
    gone = items.copy()
    items.clear()  # a source blips offline for a pass
    hu.clock.freeze(datetime(2026, 12, 15, 11, 0, tzinfo=CHI))
    await hu.tick()
    items.extend(gone)
    hu.clock.freeze(datetime(2026, 12, 15, 12, 0, tzinfo=CHI))
    assert await hu.tick() == [] and len(said.lines) == 1
