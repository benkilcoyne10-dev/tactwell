"""Key dates: seeded with the STEC school board dates, counted down in heads-up, editable by Basil."""
from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
import yaml

from basil.cos.headsup import HeadsUp
from basil.cos.keydates import KeyDates, countdown_text, register_keydate_tools
from basil.skills.registry import ToolContext, ToolRegistry

CHI = ZoneInfo("America/Chicago")


def test_seeded_with_school_board_dates_and_counted_down(tmp_path, clock):
    kd = KeyDates(tmp_path / "key_dates.yaml", clock)
    titles = [i["title"] for i in kd.all()]
    assert "School board nomination papers due" in titles and (tmp_path / "key_dates.yaml").is_file()
    due = next(i for i in kd.upcoming(60) if i["title"] == "School board nomination papers due")
    assert due["days_left"] == 40 and countdown_text(due) == ("School board nomination papers due in 40 days "
                                                              "(Tue Jan 5 5 PM)")


@pytest.mark.parametrize("broken", ["- date: 2027-01-05\n  title: [oops\n", "- date: 2027-13-01\n  title: x\n",
                                    "title: not a list\n"])
def test_a_broken_file_is_never_overwritten(tmp_path, clock, broken):
    path = tmp_path / "key_dates.yaml"
    path.write_text(broken, encoding="utf-8")
    kd = KeyDates(path, clock)
    assert kd.all() == []
    for change in (lambda: kd.add("2026-12-10", "New one"), lambda: kd.replace_auto("x", [{"date": "2026-12-11",
                   "title": "Auto"}]), lambda: kd.remove("anything")):
        with pytest.raises(ValueError):
            change()
    assert path.read_text(encoding="utf-8") == broken


def test_a_mistyped_entry_stays_in_the_file(tmp_path, clock):
    path = tmp_path / "key_dates.yaml"
    path.write_text("- date: Jan 5\n  title: Mine\n", encoding="utf-8")
    kd = KeyDates(path, clock)
    kd.add("2026-12-10", "New one")
    assert [i["title"] for i in kd.all()] == ["New one"] and "Jan 5" in path.read_text(encoding="utf-8")


async def test_heads_up_shows_it_in_the_window_and_says_it_the_day_before(tmp_path, db, clock):
    kd = KeyDates(tmp_path / "key_dates.yaml", clock)

    class Notes:
        said: list = []

        async def notify(self, kind, text, **_):
            self.said.append(text)

    hu = HeadsUp(clock, db, notifier=Notes())
    hu.keydates = kd
    texts = [i["text"] for i in await hu.items()]
    assert not any("papers due" in t for t in texts)  # 40 days out: outside its 21-day window
    clock.freeze(datetime(2026, 12, 20, 9, tzinfo=CHI))
    assert any(t.startswith("School board nomination papers due in 16 days") for t in [i["text"] for i in await hu.items()])
    clock.freeze(datetime(2027, 1, 4, 9, tzinfo=CHI))
    await hu.tick()
    assert Notes.said == ["Heads up: School board nomination papers due tomorrow (Tue Jan 5 5 PM)."]


async def test_basil_can_add_and_remove_dates(tmp_path, clock):
    kd = KeyDates(tmp_path / "key_dates.yaml", clock)
    registry = ToolRegistry()
    register_keydate_tools(registry, kd)
    out = await registry.execute("key_date_add", {"date": "2026-12-10", "title": "Car registration renewal",
                                                  "warn_days": 10}, ToolContext())
    assert out.data["saved"]["title"] == "Car registration renewal"
    listed = (await registry.execute("key_dates", {"days": 30}, ToolContext())).data["upcoming"]
    assert any(i["title"] == "Car registration renewal" and i["days_left"] == 14 for i in listed)
    assert (await registry.execute("key_date_remove", {"title": "registration"}, ToolContext())).data["removed"] == 1


def test_an_unquoted_or_unreadable_time_keeps_the_date() -> None:
    from basil.cos.keydates import KeyDates, countdown_text

    typed = KeyDates._entry({"date": "2027-01-05", "title": "Filing", "time": 1020})
    odd = KeyDates._entry({"date": "2027-01-05", "title": "Filing", "time": "after lunch"})
    assert typed["time"] == "17:00" and "time" not in odd
    assert countdown_text({**typed, "days_left": 3})


def test_the_file_is_parsed_only_when_it_changes(tmp_path, clock, monkeypatch):
    kd = KeyDates(tmp_path / "key_dates.yaml", clock)
    kd.all()  # seeds the file
    parses = []
    real = yaml.safe_load
    monkeypatch.setattr(yaml, "safe_load", lambda text: parses.append(1) or real(text))
    first = kd.all()
    assert kd.all() == first and parses == []  # the seeding call already parsed it
    kd.path.write_text("- date: 2026-12-09\n  title: Edited by hand\n", encoding="utf-8")
    assert [i["title"] for i in kd.all()] == ["Edited by hand"] and len(parses) == 1
