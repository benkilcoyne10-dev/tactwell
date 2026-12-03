"""Travel-day lock-screen card: the sequence of updates for today's real itinerary shape, one card, one sound."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from basil.clock import Clock
from basil.cos.flying import flight_legs
from basil.cos.travelcard import TravelCard, stage
from tests.conftest import CHICAGO

EVENTS = [
    {"title": "Flight to Chicago (AA 4482)", "start": "2026-11-27T17:33:00-06:00", "end": "2026-11-27T19:52:00-06:00"},
    {"title": "Flight home: AA 3527 Chicago O'Hare to Springfield", "start": "2026-11-27T23:00:00-06:00",
     "end": "2026-11-28T00:16:00-06:00"},
]
LEGS = flight_legs(EVENTS, CHICAGO)
TAIL = " · AA 4482 to Chicago boards 5:03 PM"


def at(h: int, m: int = 0, day: int = 27) -> datetime:
    return datetime(2026, 11, day, h, m, tzinfo=CHICAGO)


def test_the_days_sequence() -> None:
    times = (at(9), at(14, 50), at(15, 10), at(16, 0), at(17, 10), at(18), at(20), at(22, 40), at(23, 30),
             at(0, 20, 28), at(1, 30, 28))
    assert [(stage(LEGS, t) or {}).get("text") for t in times] == [
        "Leave for the airport by 3:03 PM" + TAIL,
        "Time to head out: leave by 3:03 PM" + TAIL,
        "Leave for the airport now" + TAIL,
        "AA 4482 to Chicago boards 5:03 PM · departs 5:33 PM",
        "Boarding now: AA 4482 to Chicago · departs 5:33 PM",
        "In the air to Chicago · lands 7:52 PM · then AA 3527 at 11 PM",
        "Chicago: 3 h 00 m to your connection · AA 3527 boards 10:30 PM",
        "Boarding now: AA 3527 to Springfield · departs 11 PM",
        "In the air to Springfield · lands 12:16 AM",
        "Landed in Springfield · that's the trip done",
        None,
    ]
    assert [t for t in times if (stage(LEGS, t) or {}).get("sound")] == [at(14, 50)]  # one moment worth a sound
    assert stage(LEGS, at(0, 20, 28))["clear_after_s"] == 180  # the landed card clears itself


class Push:
    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    async def send(self, title: str, body: str, **kw: Any) -> int:
        self.sent.append({"title": title, "body": body, **kw})
        return 1


class Flight:
    legs = LEGS

    async def refresh(self) -> None:
        return None


async def test_one_card_updated_in_place_with_one_sound(db) -> None:  # type: ignore[no-untyped-def]
    clock = Clock("America/Chicago")
    push = Push()
    quiet = {"on": False}
    card = TravelCard(db, clock, Flight(), push, quiet=lambda: quiet["on"])
    for t in (at(9), at(9, 2), at(14, 50), at(15, 10), at(18), at(23, 30)):
        clock.freeze(t)
        await card.tick()
    quiet["on"] = True
    clock.freeze(at(0, 20, 28))
    await card.tick()
    assert [(p["body"], p["silent"]) for p in push.sent] == [
        ("Leave for the airport by 3:03 PM" + TAIL, True),  # 9:02 changed nothing: no resend
        ("Time to head out: leave by 3:03 PM" + TAIL, False),  # the one sound
        ("Leave for the airport now" + TAIL, True),
        ("In the air to Chicago · lands 7:52 PM · then AA 3527 at 11 PM", True),
        ("In the air to Springfield · lands 12:16 AM", True),
        ("Landed in Springfield · that's the trip done", True),
    ]
    assert {p["tag"] for p in push.sent} == {"travel-day"}  # always the same card, replaced in place
    assert push.sent[-1]["expires_in"] == 180 and push.sent[0]["expires_in"] == 0


def test_a_connection_never_says_leave_for_the_airport() -> None:
    from datetime import datetime, timedelta

    from basil.cos.travelcard import stage

    day = datetime(2026, 12, 5)
    legs = [{"key": k, "code": k, "title": f"{k} to O'Hare (ORD)", "dep": day + timedelta(hours=d),
             "arr": day + timedelta(hours=a)} for k, d, a in (("AA 1", 8, 10), ("AA 2", 14, 16))]
    card = stage(legs, day + timedelta(hours=11, minutes=20))
    assert card and "airport" not in card["text"] and "connection" in card["text"]
