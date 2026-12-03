"""Audit of Nov 30: removing by name takes only what was named (a key date, a line in the operating manual)."""
from __future__ import annotations

from basil.clock import Clock
from basil.cos.keydates import KeyDates, register_keydate_tools
from basil.cos.opmanual import OperatingManual as OpManual
from basil.skills.registry import ToolContext, ToolRegistry

TITLES = ("School board nomination papers can start circulating", "School board nomination papers due",
          "School board primary", "Library card renewal")


def _dates(tmp_path, clock) -> KeyDates:  # type: ignore[no-untyped-def]
    kd = KeyDates(tmp_path / "key_dates.yaml", clock)
    for item in list(kd.all()):
        kd.remove(item["title"])
    for n, title in enumerate(TITLES):
        kd.add(f"2027-01-{n + 10:02d}", title)
    return kd


async def test_a_broad_name_removes_nothing_and_says_which_fit(tmp_path, clock: Clock) -> None:
    kd = _dates(tmp_path, clock)
    registry = ToolRegistry()
    register_keydate_tools(registry, kd)
    for broad in ("school board", "papers"):
        out = (await registry.execute("key_date_remove", {"title": broad}, ToolContext())).data
        assert out["removed"] == 0 and len(out["matches"]) >= 2
    for nothing in ("", "  ", "board mee", "r"):
        assert kd.remove(nothing) == 0
    assert len(kd.all()) == len(TITLES)


async def test_one_date_goes_by_part_or_all_of_its_title(tmp_path, clock: Clock) -> None:
    kd = _dates(tmp_path, clock)
    assert kd.remove("library card") == 1 and kd.remove("School board primary") == 1
    assert [i["title"] for i in kd.all()] == list(TITLES[:2])


def test_the_manual_drops_whole_words_only(db, clock) -> None:  # type: ignore[no-untyped-def]
    manual = OpManual(db, clock)
    manual.add("energy", "Mornings are sharpest")
    assert manual.remove(words="run") is None and manual.remove(words="in") is None
    assert manual.remove(words="mornings")["text"] == "Mornings are sharpest" and manual.entries() == []


def test_a_practice_named_without_a_day_removes_none(tmp_path) -> None:  # type: ignore[no-untyped-def]
    from basil.clock import Clock
    from basil.cos.keydates import KeyDates

    dates = KeyDates(tmp_path / "k.yaml", Clock("America/Chicago"))
    dates.path.write_text("[]", encoding="utf-8")
    for day in ("2027-04-05", "2027-04-07"):
        dates.add(day, "Lacrosse practice", routine=True)
    assert dates.remove("lacrosse practice") == 0 and len(dates.all()) == 2
    assert dates.remove("lacrosse practice", "2027-04-07") == 1
    assert [d["date"] for d in dates.all()] == ["2027-04-05"]
