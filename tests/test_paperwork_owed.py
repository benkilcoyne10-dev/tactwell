""""What paperwork do I owe?" reads only the dates the user has given."""

from datetime import timedelta

from basil.cos.keydates import KeyDates


async def test_what_paperwork_do_i_owe(tmp_path, clock) -> None:  # type: ignore[no-untyped-def]
    dates = KeyDates(tmp_path / "keydates.yaml", clock)
    ask = dates.instant
    assert await ask("what paperwork do I owe?", True) == (
        "I have no paperwork dates from you in the next year.", "paperwork_owed")
    today = clock.now().date()
    dates.add((today + timedelta(days=10)).isoformat(), "Signed forms to the program")
    dates.add((today + timedelta(days=1)).isoformat(), "Clearance letter", tag="paperwork")
    dates.add((today + timedelta(days=5)).isoformat(), "Haircut")
    said = (await ask("Basil, what paperwork do I still owe", True))[0]  # type: ignore[index]
    assert said.startswith("Clearance letter, ") and "Signed forms to the program" in said
    assert "in 10 days" in said and "tomorrow" in said and "Haircut" not in said
    assert await ask("what paperwork do I owe", False) is None
