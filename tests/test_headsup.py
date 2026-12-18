"""Heads-up: Basil notices what's coming and says the urgent things once."""
from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from basil.clock import Clock
from basil.cos.headsup import HeadsUp

CHI = ZoneInfo("America/Chicago")


class FakeWeather:
    enabled = True

    def __init__(self, hours, now=None):
        self.data = {"available": True, "now": now or {"feels_f": 30, "wind_mph": 8}, "hours": hours, "days": []}

    async def get(self):
        return self.data


class FakeGoogle:
    def __init__(self, events):
        self._events = events

    async def events(self, start, end):
        return [dict(e) for e in self._events]


class FakeHealth:
    def __init__(self, score, demo=False, battery=25):
        self.s = {"demo": demo, "readiness": {"score": score}, "latest": {"body_battery": battery}}

    def summary(self, day):
        return self.s


class FakeNotifier:
    def __init__(self):
        self.said = []

    async def notify(self, kind, text, urgent=False, room=None, speak=True):
        self.said.append((kind, text))
        return {}


def clock_at(h, m=0):
    c = Clock("America/Chicago")
    c.freeze(datetime(2026, 11, 26, h, m, tzinfo=CHI))
    return c


async def test_snow_soon_an_event_soon_and_a_flight_tomorrow(db):
    weather = FakeWeather([{"time": "2026-11-26T15:00", "label": "Light snow", "icon": "snow", "precip_pct": 70}])
    google = FakeGoogle([
        {"id": "m", "title": "Coffee with Dana", "start": "2026-11-26T14:30:00-06:00", "location": "MSBC"},
        {"id": "f", "title": "Flight to Chicago O'Hare (AA 4482)", "start": "2026-11-27T17:33:00-06:00",
         "location": "Denver DEN"},
        {"id": "far", "title": "Dentist", "start": "2026-11-30T09:00:00-06:00"},
    ])
    hu = HeadsUp(clock_at(14, 0), db, weather, google, FakeHealth(80))
    items = await hu.items()
    texts = [i["text"] for i in items]
    assert texts[0] == "Coffee with Dana in 30 min · MSBC"  # the most pressing thing leads
    assert "Light snow at 3 PM, 70% chance" in texts
    assert "AA 4482 tomorrow at 5:33 PM · airport by 3:33 PM" in texts
    assert not any("Dentist" in t for t in texts)  # too far off to mention
    assert {i["kind"]: i["urgent"] for i in items} == {"event": True, "weather": True, "flight": False}


async def test_urgent_items_are_said_once_and_quiet_ones_never(db):
    notifier = FakeNotifier()
    google = FakeGoogle([{"id": "m", "title": "Call Mom", "start": "2026-11-26T14:20:00-06:00"}])
    hu = HeadsUp(clock_at(14, 0), db, FakeWeather([]), google, FakeHealth(40), notifier=notifier)
    assert await hu.tick() and notifier.said == [("heads_up", "Heads up: Call Mom starts in 20 min.")]
    assert await hu.tick() == []  # already said
    assert len(notifier.said) == 1  # the low-recovery note shows on screen but is never spoken


async def test_recovery_and_plan_deadlines_and_no_demo_data(db):
    class Fresh:
        available = True

        def open_items(self):
            return [{"key": "jf", "title": "Get the JF clearance letter", "days_left": 1},
                    {"key": "llc", "title": "File the LLC", "days_left": 20}]

    hu = HeadsUp(clock_at(9), db, None, None, FakeHealth(48), Fresh())
    texts = [i["text"] for i in await hu.items()]
    assert "Due tomorrow: Get the JF clearance letter" in texts and not any("LLC" in t for t in texts)
    assert "Go easy today: readiness 48 · body battery 25" in texts  # the numbers, not just advice
    sample = HeadsUp(clock_at(9), db, None, None, FakeHealth(30, demo=True))
    assert await sample.items() == []  # the simulator's sample body never raises a flag


async def test_flight_day_says_when_to_be_at_the_airport(db):
    notifier = FakeNotifier()
    google = FakeGoogle([{"id": "f", "title": "Flight to Chicago O'Hare (AA 4482)",
                          "start": "2026-11-27T17:33:00-06:00", "location": "Denver DEN"}])
    c = clock_at(14)
    c.freeze(datetime(2026, 11, 27, 14, 30, tzinfo=CHI))  # an hour before "airport by 3:33"
    hu = HeadsUp(c, db, None, google, None, notifier=notifier)
    assert await hu.tick()
    assert notifier.said == [("heads_up", "Heads up: AA 4482 leaves at 5:33 PM from Denver DEN. "
                                          "Aim to be at the airport by 3:33 PM.")]


async def test_evening_look_ahead_once_a_day(db):
    notifier = FakeNotifier()
    google = FakeGoogle([
        {"id": "m", "title": "Meditate (10 min)", "start": "2026-11-27T09:40:00-06:00"},
        {"id": "f1", "title": "Flight to Chicago O'Hare (AA 4482)", "start": "2026-11-27T17:33:00-06:00"},
        {"id": "f2", "title": "Flight home: AA 3527 Chicago O'Hare to Springfield", "start": "2026-11-27T23:00:00-06:00"},
    ])
    weather = FakeWeather([])
    weather.data["days"] = [{"date": "2026-11-27", "high_f": 39.4, "low_f": 23, "label": "Light snow"}]
    hu = HeadsUp(clock_at(20, 15), db, weather, google, None, notifier=notifier)
    hu.home_place = "Springfield"
    assert await hu.evening_tick() == ""  # not 8:30 yet
    hu.clock.freeze(datetime(2026, 11, 26, 20, 31, tzinfo=CHI))
    said = await hu.evening_tick()
    assert said == ("Tomorrow: Meditate (10 min) at 9:40 AM, AA 4482 at 5:33 PM, so be at the airport by 3:33 PM, "
                    "and the connection, AA 3527, at 11 PM. Springfield: 39 and light snow.")  # no packing or road advice
    assert notifier.said == [("evening", said)]
    assert await hu.evening_tick() == ""  # once a day


async def test_welcome_home_once_after_the_last_leg(db):
    notifier = FakeNotifier()
    google = FakeGoogle([
        {"id": "f1", "title": "Flight to Chicago O'Hare (AA 4482)", "start": "2026-11-27T17:33:00-06:00",
         "end": "2026-11-27T19:52:00-06:00"},
        {"id": "f2", "title": "Flight home: AA 3527 Chicago O'Hare to Springfield", "start": "2026-11-27T23:00:00-06:00",
         "end": "2026-11-28T00:16:00-06:00"},
    ])

    class Fresh:
        available = True

        def snapshot(self):
            return {"moved_in": "2026-12-01"}

        def open_items(self):
            return [{"title": "Forward your mail", "days_left": 3}]

    hu = HeadsUp(clock_at(20), db, None, google, None, Fresh(), notifier=notifier)
    hu.home_place = "Springfield"
    hu.clock.freeze(datetime(2026, 11, 27, 20, 30, tzinfo=CHI))
    assert await hu.arrival_tick() == ""  # at O'Hare: one more leg to go
    hu.clock.freeze(datetime(2026, 11, 28, 0, 40, tzinfo=CHI))
    said = await hu.arrival_tick()
    assert said == ("Welcome back to Springfield. You made it. 3 days until move-in. "
                    "When you're rested, the next step is Forward your mail.")
    assert await hu.arrival_tick() == "" and len(notifier.said) == 1  # once


async def test_a_signed_out_calendar_is_not_a_crash(db):
    class SignedOut:
        async def events(self, *a):
            raise RuntimeError("invalid_grant")

    hu = HeadsUp(clock_at(20), db, None, SignedOut(), notifier=FakeNotifier())
    assert await hu.arrival_tick() == ""
    assert await hu.trip_landing() == ""


async def test_weather_along_the_route_only_when_it_matters(db):
    from basil.integrations import airports

    assert airports.legs("Flight to Chicago O'Hare (AA 4482)", "Denver DEN") == ("DEN", "ORD")
    assert airports.legs("Flight home: AA 3527 Chicago O'Hare to Springfield", "ORD") == ("ORD", "SGF")
    google = FakeGoogle([
        {"id": "f1", "title": "Flight to Chicago O'Hare (AA 4482)", "location": "Denver DEN",
         "start": "2026-11-27T17:33:00-06:00", "end": "2026-11-27T19:52:00-06:00"},
        {"id": "f2", "title": "Flight home: AA 3527 Chicago O'Hare to Springfield", "location": "ORD",
         "start": "2026-11-27T23:00:00-06:00", "end": "2026-11-28T00:16:00-06:00"},
    ])
    skies = {"DEN": "Clear", "ORD": "Light snow", "SGF": "Overcast"}

    def wx(code):
        class W:
            async def get(self):
                hours = [{"time": f"2026-11-{d}T{h:02d}:00", "label": skies[code], "icon": "snow", "precip_pct": 60}
                         for d in (27, 28) for h in range(24)]
                return {"available": True, "hours": hours}
        return W()

    hu = HeadsUp(clock_at(14), db, None, google, None)
    hu.airport_weather_factory = wx
    route = [i for i in await hu.items() if i["kind"] == "route_weather"]
    assert [i["text"] for i in route] == ["Light snow at O'Hare around your 7:52 PM landing (60%)",
                                          "Light snow at O'Hare around your 11:00 PM departure (60%)"]
    assert [i["ends"] for i in route] == ["2026-11-27T19:52:00-06:00", "2026-11-27T23:00:00-06:00"]
    skies["ORD"] = "Clear"
    hu2 = HeadsUp(clock_at(14), db, None, google, None)
    hu2.airport_weather_factory = wx
    assert not [i for i in await hu2.items() if i["kind"] == "route_weather"]  # fine weather: nothing to say


async def test_move_in_countdown(db):
    class Fresh:
        available = True

        def snapshot(self):
            return {"moved_in": "2026-12-01"}

        def open_items(self):
            return []

    texts = [i["text"] for i in await HeadsUp(clock_at(9), db, None, None, None, Fresh()).items()]
    assert texts == ["Move-in in 5 days (Tue)"]


async def test_the_briefing_says_what_is_coming(db, bus):
    from basil.tools.briefing import BriefingService

    google = FakeGoogle([{"id": "f", "title": "Flight home (AA 3527)", "start": "2026-11-27T17:00:00-06:00",
                          "location": "ORD"}])
    service = BriefingService(clock_at(7, 30), bus, db, user_name="the user")
    service.headsup = HeadsUp(clock_at(7, 30), db, None, google, None)
    text = service.plain_text(await service.gather())
    assert "Heads up: AA 3527 tomorrow at 5 PM from ORD." in text


async def test_every_turn_carries_the_next_two_days(settings, fake_client):
    from basil.app import BasilApp

    app = BasilApp(settings, client=fake_client, background=False)
    try:
        ctx = await app._context("what's next?", "chat", None)
        assert "calendar" in ctx  # answered from context: no calendar tool round trip for "what's next?"

        async def slow(*a, **k):
            import asyncio

            await asyncio.sleep(60)

        app.google.events = slow  # a hung Google call never holds up a reply
        import time

        t = time.perf_counter()
        ctx = await app._context("hi", "chat", None)
        # half the hang: proves the reply didn't wait for it, without failing on a busy PC
        assert time.perf_counter() - t < 30 and "now:" in ctx
    finally:
        app.db.close()


async def test_a_broken_source_doesnt_hide_the_others(db):
    class Broken:
        enabled = True

        async def get(self):
            raise RuntimeError("offline")

    google = FakeGoogle([{"id": "m", "title": "Standup", "start": "2026-11-26T09:10:00-06:00"}])
    hu = HeadsUp(clock_at(9), db, Broken(), google, None)
    assert [i["text"] for i in await hu.items()] == ["Standup in 10 min"]


class HungWeather:
    """The weather service on a dead line."""
    enabled = True

    async def get(self):
        import asyncio

        await asyncio.sleep(30)


async def test_a_hung_source_sits_out_alone(db, monkeypatch):
    import time

    from basil.cos import headsup

    monkeypatch.setattr(headsup, "SOURCE_S", 0.2)
    google = FakeGoogle([{"id": "m", "title": "Standup", "start": "2026-11-26T09:10:00-06:00"}])
    hu = HeadsUp(clock_at(9), db, HungWeather(), google, None)
    started = time.perf_counter()
    assert [i["text"] for i in await hu.items()] == ["Standup in 10 min"]  # the calendar still comes through
    assert time.perf_counter() - started < 20  # the weather's limit, not the 30 s it would hang


async def test_a_cancelled_refresh_leaves_nothing_unawaited(db):
    """A caller's own limit (the chat's 2.5 s glance) cancelling mid-refresh used to leave every source after the hung
    one never awaited: "coroutine 'HeadsUp._training' was never awaited", and those heads-ups were gone."""
    import asyncio
    import gc
    import warnings

    import pytest

    hu = HeadsUp(clock_at(9), db, HungWeather(), FakeGoogle([]), FakeHealth(40))
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(hu.items(), 0.1)
        gc.collect()
    assert not [w for w in caught if "never awaited" in str(w.message)]


async def test_one_pass_never_raises_more_than_three_lines_and_loses_none(db):
    notifier = FakeNotifier()
    hu = HeadsUp(clock_at(14, 0), db, None, None, None, notifier=notifier)

    async def five():
        return [{"key": f"k{n}", "urgent": True, "kind": "event", "text": f"call {n}"} for n in range(5)]

    hu.items = five
    assert await hu.tick() == ["k0", "k1", "k2"]
    assert await hu.tick() == ["k3", "k4"]
    assert await hu.tick() == []
