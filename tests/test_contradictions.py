"""Contradiction catcher: both sources when they disagree, nothing when they agree, shown on one day only.
Mocked sources; no network, no model."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from basil.cos.contradictions import Contradictions, find, find_mail, moved_to

TODAY = date(2026, 11, 30)
DUE = {"date": "2027-01-05", "time": "17:00", "title": "School board nomination papers due", "tag": "school board"}
START = {"date": "2026-12-01", "title": "School board nomination papers can start circulating",
         "tag": "school board"}


def event(start: str, title: str = "School board nomination papers due") -> dict[str, Any]:
    return {"start": start, "title": title}


def mission(deadline: str) -> dict[str, Any]:
    return {"id": "school_board", "name": "School board seat", "deadline": deadline}


def test_agreement_says_nothing() -> None:
    events = [event("2027-01-05T17:00:00-06:00"), event("2026-12-08T18:00:00-06:00", "School board meeting")]
    assert find([START, DUE], events, [mission("2027-01-05")], TODAY) == []


def test_each_disagreement_shows_both_sources() -> None:
    moved = find([DUE], [event("2027-01-06")], [], TODAY)
    assert len(moved) == 1 and "key dates says Tue Jan 5, 2027" in moved[0]["text"]
    assert "calendar says Wed Jan 6, 2027" in moved[0]["text"]
    later = find([DUE], [event("2027-01-05T16:00:00-06:00")], [], TODAY)
    assert "5:00 PM" in later[0]["text"] and "4:00 PM" in later[0]["text"]
    other = find([START, DUE], [], [mission("2027-01-12")], TODAY)
    assert len(other) == 1 and "School board seat mission deadline says Tue Jan 12" in other[0]["text"]
    twice = find([DUE, {**DUE, "date": "2027-01-07"}], [], [], TODAY)
    assert "another key date" in twice[0]["text"]


async def test_shown_the_day_it_is_found_once_and_demo_calendar_ignored(db) -> None:
    class Dates:
        def all(self) -> list[dict[str, Any]]:
            return [DUE]

    class Google:
        name = "google"

        async def events(self, a: Any, b: Any) -> list[dict[str, Any]]:
            return [event("2027-01-06")]

    catcher = Contradictions(db, Dates(), google=Google())
    now = datetime(2026, 11, 30, 9, 0)
    assert len(await catcher.heads_up(now)) == 1 and len(await catcher.heads_up(now)) == 1
    assert await catcher.heads_up(now + timedelta(days=1)) == []
    fixture = Google()
    fixture.name = "fixture"
    assert await Contradictions(db, Dates(), google=fixture).check(now) == []


def mail(text: str, subject: str = "Moved: School board nomination papers due") -> dict[str, Any]:
    return {"id": "m1", "from": "City Clerk", "subject": subject, "text": text, "sent": TODAY}


def test_reads_only_the_stated_new_date_and_time() -> None:
    assert moved_to("It was moved from Jan 5 to Wednesday, Jan. 6 at 4 p.m. Thanks", TODAY) == ("2027-01-06", "16:00")
    assert moved_to("New time: 4:30pm", TODAY) == ("", "16:30")
    assert moved_to("We rescheduled for 1/6/27", TODAY) == ("2027-01-06", "")
    assert moved_to("We moved to a new office. Forms are due Jan 9", TODAY) == ("", "")
    assert moved_to("It moved to Thursday", TODAY) == ("", "")


def test_a_move_in_mail_that_the_records_do_not_show() -> None:
    events = [event("2027-01-05T17:00:00-06:00")]
    found = find_mail([DUE], events, [mail("It moved to January 6 at 4 pm")], TODAY)
    assert len(found) == 1 and "an email from City Clerk says Wed Jan 6, 2027 at 4:00 PM" in found[0]["text"]
    assert "5:00 PM" in found[0]["text"]
    # the calendar already shows the new time; another subject; the newest email agrees
    assert find_mail([DUE], [event("2027-01-06T16:00:00-06:00")], [mail("It moved to January 6 at 4 pm")], TODAY) == []
    assert find_mail([DUE], events, [mail("It moved to January 6", "Dentist visit moved")], TODAY) == []
    assert find_mail([DUE], events, [mail("changed to 5 pm"), mail("moved to January 6")], TODAY) == []


def test_all_day_entry_states_no_time() -> None:
    whole = {**event("2027-01-05T00:00:00-06:00"), "all_day": True}
    assert find([DUE], [whole], [], TODAY) == []
    assert find_mail([], [whole], [mail("new time: 4 pm")], TODAY) == []


async def test_mail_is_read_hourly_and_its_failure_keeps_the_rest(db) -> None:
    class Dates:
        def all(self) -> list[dict[str, Any]]:
            return [DUE]

    class Google:
        name = "google"
        asked = 0
        down = False

        async def events(self, a: Any, b: Any) -> list[dict[str, Any]]:
            return [event("2027-01-06")]

        async def emails(self, **kw: Any) -> list[dict[str, Any]]:
            self.asked += 1
            if self.down:
                raise OSError("offline")
            return [{"id": "m1", "from": "City Clerk", "subject": DUE["title"] + " moved", "date": ""}]

        async def message_text(self, msg_id: str, limit: int = 8000) -> str:
            return "The deadline moved to January 8."

    google = Google()
    catcher = Contradictions(db, Dates(), google=google)
    now = datetime(2026, 11, 30, 9, 0)
    assert len(await catcher.check(now)) == 2 and len(await catcher.check(now)) == 2 and google.asked == 1
    google.down = True
    assert len(await catcher.check(now + timedelta(hours=2))) == 1
