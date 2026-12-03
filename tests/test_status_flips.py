from datetime import datetime

from basil.cos import mutes
from basil.cos.statusflips import StatusFlips, cause, detect, line


class FakeDB:
    def __init__(self):
        self.s = {}

    def get_setting(self, key, default=""):
        return self.s.get(key, default)

    def set_setting(self, key, value):
        self.s[key] = value


class FakeMissions:
    def __init__(self):
        self.rows = []

    def board(self):
        return {"missions": self.rows}


def row(status, value=41, **kw):
    r = {"id": "school-board", "name": "Campaign", "status": status, "value": value, "target": 150,
         "unit": "signatures", "days_left": 12, "pace": {"line": "at this pace 96 by Dec 10; about 9 more a day"}}
    r.update(kw)
    return r


NIGHT = datetime(2026, 11, 28, 22, 0)


def test_cause_carries_the_numbers():
    assert cause(row("behind")) == "41 of 150 signatures, 12 days left; at this pace 96 by Dec 10; about 9 more a day"
    assert cause({"value": 3, "target": None, "unit": "", "days_left": None, "pace": None}) == "3"
    assert cause({"value": None}) == ""


def test_first_sighting_is_only_a_baseline():
    flips, seen = detect({}, [row("behind")])
    assert flips == [] and seen == {"school-board": "behind"}


def test_flip_worse_and_back():
    flips, seen = detect({"school-board": "on_track"}, [row("behind")])
    assert [(f["from"], f["to"], f["worse"]) for f in flips] == [("on_track", "behind", True)]
    assert line(flips[0]).startswith("Campaign went behind: 41 of 150 signatures")
    flips, _ = detect({"school-board": "at_risk"}, [row("on_track")])
    assert line(flips[0]).startswith("Campaign is back to on track:")


def test_unknown_done_and_proposed_never_flip_or_reset_the_baseline():
    for r in (row("unknown"), row("done"), row("at_risk", proposed=True)):
        flips, seen = detect({"school-board": "on_track"}, [r])
        assert flips == [] and seen == {"school-board": "on_track"}


def test_heads_up_once_per_flip_no_repeats():
    db, m = FakeDB(), FakeMissions()
    s = StatusFlips(db, m)
    m.rows = [row("on_track")]
    assert s.heads_up(NIGHT) == []
    m.rows = [row("behind")]
    first = s.heads_up(NIGHT)
    assert len(first) == 1 and first[0]["kind"] == "mission" and first[0]["tone"] == "warn"
    assert first[0]["key"] == "missionflip:school-board:behind:2026-11-28"
    assert "41 of 150 signatures" in first[0]["text"]
    # the same status again later: the same one line (same key), never a second flip
    again = s.heads_up(NIGHT.replace(hour=23))
    assert [i["key"] for i in again] == [first[0]["key"]]
    assert len(__import__("json").loads(db.s["missions.flips"])) == 1
    # the next day it's gone
    assert s.heads_up(datetime(2026, 11, 29, 9, 0)) == []


def test_two_flips_in_a_day_show_where_it_ended():
    db, m = FakeDB(), FakeMissions()
    s = StatusFlips(db, m)
    for st in ("on_track", "behind", "at_risk"):
        m.rows = [row(st)]
        items = s.heads_up(NIGHT)
    assert [i["key"] for i in items] == ["missionflip:school-board:at_risk:2026-11-28"]


def test_broken_board_never_breaks_heads_up():
    class Broken:
        def board(self):
            raise RuntimeError("down")
    assert StatusFlips(FakeDB(), Broken()).heads_up(NIGHT) == []


def test_mutable_like_any_kind():
    assert mutes.topic_for("stop telling me about mission status") == "mission status"
    assert "mission" in mutes.TOPICS["mission status"][0]
