"""'Snooze garage alerts for an hour' answers without the model."""
import pytest

from basil.autonomy.snooze import AlertSnoozes
from basil.undo import UndoJournal
from tests.test_instant import make


def setup(db, clock):  # type: ignore[no-untyped-def]
    inst = make(db, clock)[0]
    inst.undo = UndoJournal(db)
    inst.snoozes = AlertSnoozes(db)
    return inst


@pytest.mark.parametrize("said,area,minutes", [
    ("snooze garage alerts for an hour", "garage", 60),
    ("quiet the front door alerts for 20 minutes", "front door", 20),
    ("mute porch alerts", "porch", 60),
    ("silence the garage alerts for 99 hours", "garage", 720),
])
async def test_quiets_one_area(db, clock, said, area, minutes) -> None:  # type: ignore[no-untyped-def]
    inst = setup(db, clock)
    reply = await inst.answer(said, person=True)
    assert reply.startswith(f"{area.capitalize()} alerts are quiet for ")
    assert "Away alerts still come through." in reply
    assert inst.snoozes.minutes_left() == {area: minutes}


async def test_list_and_bring_back(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst = setup(db, clock)
    assert await inst.answer("what's snoozed", person=True) == "No alerts are snoozed."
    await inst.answer("snooze garage alerts for an hour", person=True)
    await inst.answer("snooze porch alerts", person=True)
    assert "Garage alerts are quiet" in await inst.answer("which alerts are snoozed", person=True)
    assert await inst.answer("turn the garage alerts back on", person=True) == "Garage alerts are back on."
    assert list(inst.snoozes.active()) == ["porch"]
    assert await inst.answer("turn all alerts back on", person=True) == "All alerts are back on."
    assert inst.snoozes.active() == {}


@pytest.mark.parametrize("said", ["snooze all alerts", "snooze garage alerts for 0 minutes"])
async def test_unclear_goes_to_the_model(db, clock, said) -> None:  # type: ignore[no-untyped-def]
    inst = setup(db, clock)
    assert await inst.answer(said, person=True) is None
    assert inst.snoozes.active() == {}


async def test_undo_takes_the_snooze_back(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst = setup(db, clock)
    await inst.answer("snooze garage alerts for an hour", person=True)
    assert (await inst.undo.undo())["undone"]
    assert inst.snoozes.active() == {}


async def test_only_a_person_quiets_alerts(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst = setup(db, clock)
    assert await inst.answer("snooze garage alerts for an hour", person=False) is None
    assert inst.snoozes.active() == {}
