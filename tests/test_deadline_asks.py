""""What deadlines do I have this month?" and "what's my to do list" answer in code."""
from basil.cos.instant import _TASKS
from basil.cos.keydates import KeyDates


async def test_deadlines_by_span(tmp_path, clock) -> None:  # type: ignore[no-untyped-def]
    held = KeyDates(tmp_path / "key_dates.yaml", clock)
    assert await held.instant("what deadlines do I have?", True) == (
        "No deadlines on your key dates in the next 60 days.", "deadlines")
    today = clock.now().date()
    for days, title in ((0, "Permit"), (45, "Filing")):
        held.add(today.fromordinal(today.toordinal() + days).isoformat(), title)
    said, _ = await held.instant("Basil, what are my deadlines this week?", True)  # type: ignore[misc]
    assert said.startswith("Permit, ") and "Filing" not in said
    said, _ = await held.instant("any deadlines", True)  # type: ignore[misc]
    assert "Permit" in said and "Filing" in said
    assert await held.instant("what deadlines do I have", False) is None


def test_to_do_list_phrasing() -> None:
    for q in ("what's my to do list", "what is my todo list", "what's my to-do list"):
        assert _TASKS.match(q), q
    assert not _TASKS.match("what's my list price")
