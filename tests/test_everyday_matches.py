"""Bug review, Nov 30: everyday words matched too much or too little (gym, packages, trips, pain, training,
"since", next move, weekly scout)."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

import pytest

from basil.cos import horizon, packages, painlog, training, upgrades
from basil.cos.since import _TRAIN
from basil.integrations.gym import GymMode


@pytest.mark.parametrize("title", ["Pull request review", "Push release", "Upper management sync", "Lower the rent call"])
def test_work_titles_are_not_heavy_sessions(title: str) -> None:
    assert not training.TRAINING_RE.search(title) and not training.HEAVY_RE.search(title)


@pytest.mark.parametrize("title", ["Push", "Pull day", "Push/Pull", "Lower body", "Upper A", "Gym: lower"])
def test_split_day_titles_still_are(title: str) -> None:
    assert training.HEAVY_RE.search(title)


def test_trips_are_trips() -> None:
    assert not any(horizon._TRIP.search(t) for t in
                   ("Weekly check-in with coach", "Train with Alex", "Dinner reservation", "Gate repair"))
    assert all(horizon._TRIP.search(t) for t in ("Flight home", "Camping trip", "Hotel check-in", "Train to Chicago"))


def test_pain_areas_are_found_anywhere_in_the_words() -> None:
    assert painlog.norm_area("lower back") == "back" and painlog.norm_area("my neck") == "neck"
    assert painlog.norm_area("left shoulder") == "shoulder" and painlog.norm_area("knee") == "knee"


def test_since_only_takes_training_questions() -> None:
    assert not any(_TRAIN.fullmatch(t) for t in ("run the dishwasher", "work out the budget", "ran the numbers"))
    assert all(_TRAIN.fullmatch(t) for t in
               ("run", "trained", "worked out", "my last workout", "went to the gym", "i lifted", "went for a run",
                "i've trained", "i been to the gym", "do cardio"))


def test_one_item_keeps_its_whole_name_and_a_window_never_ends_early() -> None:
    sent = date(2026, 12, 1)
    start, end = packages._expected("Arriving Thursday. Ordered on Nov 29", sent)
    assert start == date(2026, 12, 3) and end is None
    row: Any = packages._ITEMS.search("Shipped 1 item: Black and Decker Drill")
    assert row.group("count") == "1"


def test_the_weekly_scout_skips_machine_sessions() -> None:
    assert "autonomous".startswith(upgrades._SKIP_SESSIONS) and "briefing".startswith(upgrades._SKIP_SESSIONS)


async def test_back_to_back_clients_each_get_their_slot(db, bus, clock) -> None:  # type: ignore[no-untyped-def]
    day = "2026-12-01T"
    slots = [{"id": "a", "title": "Session: Ann", "start": day + "09:00:00-06:00", "end": day + "10:00:00-06:00"},
             {"id": "b", "title": "Session: Bo", "start": day + "10:00:00-06:00", "end": day + "11:00:00-06:00"}]

    class Google:
        async def events_now(self, now: datetime, grace: int) -> list[dict[str, Any]]:
            return [s for s in slots if datetime.fromisoformat(s["start"]) - timedelta(minutes=grace) <= now
                    <= datetime.fromisoformat(s["end"]) + timedelta(minutes=grace)]

    gym = GymMode(db, bus, clock, Google())
    clock.freeze(datetime.fromisoformat(day + "09:05:00-06:00"))
    assert (await gym.handle_motion())["client"] == "Ann"
    clock.freeze(datetime.fromisoformat(day + "10:00:00-06:00"))
    assert (await gym.handle_motion())["client"] == "Bo"
    first = db.one("SELECT ended_at, status FROM gym_sessions WHERE event_id='a'")
    assert first["status"] == "completed" and first["ended_at"] == datetime.fromisoformat(slots[0]["end"]).timestamp()


async def test_the_gym_notice_names_the_client() -> None:
    from basil.app import BasilApp
    from basil.events import Event

    said: list[str] = []

    class Notes:
        async def notify(self, kind: str, text: str, **kw: Any) -> None:
            said.append(text)

    app = BasilApp.__new__(BasilApp)
    app.notifier = Notes()
    session = {"client": "Ann", "duration_min": 55.2}
    await app._on_gym(Event("gym.session_ended", {"session": session}))
    assert said == ["Session with Ann logged, 55 minutes."]
