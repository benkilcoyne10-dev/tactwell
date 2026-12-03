"""Client session prep: half an hour before a real session with a CRM client, what to pick up."""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from basil.clock import Clock
from basil.cos.crm import ClientCRM
from basil.cos.lifts import LiftLog
from basil.cos.sessionprep import SessionPrep, match_client
from tests.conftest import CHICAGO

TODAY = [{"title": "PT session: Alex M.", "start": "2026-12-08T15:00:00-06:00", "end": "2026-12-08T16:00:00-06:00"},
         {"title": "Dentist", "start": "2026-12-08T17:00:00-06:00", "end": "2026-12-08T17:30:00-06:00"}]


class Cal:
    name = "google"

    async def events(self, start: Any, end: Any) -> list[dict[str, Any]]:
        return TODAY


def test_matching_a_title_to_a_client() -> None:
    clients = [{"name": "Alex Moreno"}, {"name": "Alex M."}, {"name": "Priya Shah"}]
    assert match_client("PT session: Alex M.", clients)["name"] == "Alex M."
    assert match_client("Training w/ Priya", clients)["name"] == "Priya Shah"  # one Priya: first name is enough
    assert match_client("Alex - lifting", clients) is None  # two Alexes: never guess
    assert match_client("Dentist", clients) is None


async def test_the_card_half_an_hour_before(db) -> None:  # type: ignore[no-untyped-def]
    clock = Clock("America/Chicago")
    clock.freeze(datetime(2026, 12, 1, 9, 0, tzinfo=CHICAGO))
    crm = ClientCRM(db, clock)
    alex = crm.add("Alex M.", stage="paying", goal="Deadlift 315 by March", note="Hips shoot up on heavy pulls")
    crm.update(alex["id"], start_date="2026-11-03", note="Next: add paused deadlifts")
    lifts = LiftLog(db, clock)
    last = datetime(2026, 12, 3, 15, 0, tzinfo=CHICAGO).timestamp()
    db.execute("INSERT INTO gym_sessions(client, started_at, ended_at, status, notes) VALUES (?,?,?,?,?)",
               ("Alex M.", last, last + 3300, "completed", "Good bracing; knees caved on the last squat set"))
    for reps, weight in ((5, 225), (5, 245), (3, 265)):
        lifts.add("deadlift", reps, weight)
        db.execute("UPDATE lift_sets SET created_at=? WHERE id=(SELECT MAX(id) FROM lift_sets)", (last + 600,))
    prep = SessionPrep(db, clock, Cal())
    clock.freeze(datetime(2026, 12, 8, 14, 20, tzinfo=CHICAGO))
    assert await prep.now() is None  # 40 minutes out: not yet
    clock.freeze(datetime(2026, 12, 8, 14, 35, tzinfo=CHICAGO))
    card = await prep.now()
    assert card is not None and card["client"] == "Alex M." and card["in_min"] == 25 and card["weeks_in"] == 5
    assert card["goal"] == "Deadlift 315 by March" and card["next"] == "Next: add paused deadlifts"
    assert card["last_session"] == {"day": "Thu Dec 3", "minutes": 55, "notes": "Good bracing; knees caved on the last squat set",
                                    "lifts": ["Deadlift 3 sets, top 265×3"]}
    assert [n["text"] for n in card["notes"]] == ["Hips shoot up on heavy pulls", "Next: add paused deadlifts"]
    clock.freeze(datetime(2026, 12, 8, 16, 1, tzinfo=CHICAGO))
    assert await prep.now() is None  # over


async def test_nothing_without_clients_or_with_the_demo_calendar(db) -> None:  # type: ignore[no-untyped-def]
    clock = Clock("America/Chicago")
    clock.freeze(datetime(2026, 12, 8, 14, 35, tzinfo=CHICAGO))
    ClientCRM(db, clock)
    assert await SessionPrep(db, clock, Cal()).now() is None  # no clients yet

    class Demo(Cal):
        name = "fixture"

    ClientCRM(db, clock).add("Alex M.", stage="paying")
    assert await SessionPrep(db, clock, Demo()).now() is None
    assert json.dumps(await SessionPrep(db, clock, Cal()).now())  # a real calendar: a card
