"""Room Pulse: off by default, three light cues, exact snapshot restore, quiet hours, lights only."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import pytest
from aiohttp.test_utils import TestClient, TestServer

from basil.app import BasilApp
from basil.cos.focus import FocusMode
from basil.cos.roompulse import HOLD_KEY, KEY, RoomPulse
from basil.events import Event, EventBus
from basil.hal.simulator import SimulatedHome
from basil.security import ConfirmationManager
from basil.server import create_app
from tests.conftest import CHICAGO, FakeAnthropic

TZ = CHICAGO
NOON = datetime(2026, 11, 26, 12, 0, tzinfo=TZ)
NIGHT = datetime(2026, 11, 26, 23, 0, tzinfo=TZ)


async def _nosleep(_seconds: float) -> None:
    return None


class Calendar:
    def __init__(self, events: list[dict[str, Any]] | None = None) -> None:
        self._events = list(events or [])

    async def events(self, start: datetime, end: datetime) -> list[dict[str, Any]]:
        out = []
        for event in self._events:
            ev_start = datetime.fromisoformat(event["start"])
            ev_end = datetime.fromisoformat(event["end"])
            if ev_end > start and ev_start < end:
                out.append(event)
        return out


class GuardHome(SimulatedHome):
    """Counts every non-light actuator so a test can prove Room Pulse never touches them."""

    def __init__(self, bus: EventBus) -> None:
        super().__init__(bus)
        self.lock_calls = 0
        self.garage_calls = 0
        self.thermostat_calls = 0
        self.mode_calls = 0
        self.light_rooms: list[str] = []

    async def set_light(self, room: str, on: bool | None = None, brightness: int | None = None,
                        color: str | None = None, source: str = "user") -> dict[str, Any]:
        self.light_rooms.append(room)
        return await super().set_light(room, on=on, brightness=brightness, color=color, source=source)

    async def set_lock(self, door: str, locked: bool, source: str = "user") -> dict[str, Any]:
        self.lock_calls += 1
        return await super().set_lock(door, locked=locked, source=source)

    async def set_garage(self, open: bool, source: str = "user") -> dict[str, Any]:
        self.garage_calls += 1
        return await super().set_garage(open, source=source)

    async def set_thermostat(self, target_f: float | None = None, mode: str | None = None,
                             source: str = "user") -> dict[str, Any]:
        self.thermostat_calls += 1
        return await super().set_thermostat(target_f=target_f, mode=mode, source=source)

    async def set_house_mode(self, mode: str, source: str = "user") -> dict[str, Any]:
        self.mode_calls += 1
        return await super().set_house_mode(mode, source=source)


def _event(eid: str, start: datetime, minutes: int = 30, title: str = "Stand-up") -> dict[str, Any]:
    return {"id": eid, "title": title, "start": start.isoformat(),
            "end": (start + timedelta(minutes=minutes)).isoformat(), "all_day": False}


async def _light(home: SimulatedHome, room: str) -> dict[str, Any]:
    return dict((await home.get_state())["rooms"][room]["light"])


@pytest.fixture
def home(bus: EventBus) -> GuardHome:
    return GuardHome(bus)


@pytest.fixture
def pulse(db, clock, home, bus) -> RoomPulse:  # type: ignore[no-untyped-def]
    clock.freeze(NOON)
    return RoomPulse(db, clock, home, bus, google=Calendar(), sleep=_nosleep,
                     quiet_start="22:00", quiet_end="08:00")


async def _enable(pulse: RoomPulse) -> None:
    await pulse.save({"on": True, "desk": "living_room", "accent": "kitchen", "door": "porch"})


def _untouched(home: GuardHome) -> None:
    assert home.lock_calls == 0 and home.garage_calls == 0
    assert home.thermostat_calls == 0 and home.mode_calls == 0
    assert home.locks["front"]["locked"] is True and home.garage["open"] is False


async def test_off_by_default_and_tick_does_nothing(pulse: RoomPulse, home: GuardHome) -> None:
    assert pulse.on is False
    assert pulse.config()["on"] is False
    before = await _light(home, "living_room")
    pulse.google = Calendar([_event("soon", NOON + timedelta(minutes=3))])
    assert await pulse.tick() == []
    assert await _light(home, "living_room") == before
    with pytest.raises(ValueError, match="Turn Room Pulse on"):
        await pulse.preview("meeting")
    _untouched(home)
    assert home.light_rooms == []


async def test_meeting_approach_pulses_desk_then_restores(pulse: RoomPulse, home: GuardHome) -> None:
    await home.set_light("living_room", on=True, brightness=42, color="purple")
    before = await _light(home, "living_room")
    await _enable(pulse)
    pulse.google = Calendar([_event("meet-1", NOON + timedelta(minutes=4))])
    seen: list[dict[str, Any]] = []

    async def watch(_seconds: float) -> None:
        seen.append(await _light(home, "living_room"))

    pulse.sleep = watch
    done = await pulse.tick()
    assert any(item.get("cue") == "meeting" for item in done)
    assert seen and seen[0]["on"] is True and seen[0]["color"] == "daylight"
    assert seen[0]["brightness"] > before["brightness"]
    assert await _light(home, "living_room") == before
    assert await pulse.tick() == []  # same event is not cued twice
    _untouched(home)


async def test_meeting_approach_restores_an_off_bulb(pulse: RoomPulse, home: GuardHome) -> None:
    await home.set_light("living_room", on=False, brightness=33, color="blue")
    before = await _light(home, "living_room")
    assert before["on"] is False
    await _enable(pulse)
    pulse.google = Calendar([_event("meet-off", NOON + timedelta(minutes=2))])
    await pulse.tick()
    assert await _light(home, "living_room") == before
    _untouched(home)


async def test_focus_on_air_holds_amber_then_restores(pulse: RoomPulse, home: GuardHome, db, clock) -> None:  # type: ignore[no-untyped-def]
    await home.set_light("porch", on=False, brightness=25, color="green")
    before = await _light(home, "porch")
    focus = FocusMode(db, clock)
    pulse.focus = focus
    await _enable(pulse)
    await focus.start(30, "deep work")
    done = await pulse.tick()
    assert any(item.get("cue") == "on_air" for item in done)
    during = await _light(home, "porch")
    assert during == {"on": True, "brightness": 40, "color": "orange"}
    await focus.stop()
    ended = await pulse.tick()
    assert any(item.get("cue") == "on_air_end" for item in ended)
    assert await _light(home, "porch") == before
    _untouched(home)


async def test_active_meeting_sets_on_air(pulse: RoomPulse, home: GuardHome) -> None:
    await home.set_light("porch", on=True, brightness=90, color="warm")
    before = await _light(home, "porch")
    await _enable(pulse)
    pulse.google = Calendar([_event("now", NOON - timedelta(minutes=5), minutes=40)])
    await pulse.tick()
    assert (await _light(home, "porch"))["color"] == "orange"
    pulse.google = Calendar([])
    await pulse.tick()
    assert await _light(home, "porch") == before
    _untouched(home)


async def test_approval_whisper_pulses_accent_then_restores(pulse: RoomPulse, home: GuardHome) -> None:
    await home.set_light("kitchen", on=True, brightness=60, color="warm")
    before = await _light(home, "kitchen")
    confirms = ConfirmationManager()
    pulse.confirmations = confirms
    await _enable(pulse)
    seen: list[dict[str, Any]] = []

    async def watch(_seconds: float) -> None:
        seen.append(await _light(home, "kitchen"))

    pulse.sleep = watch

    async def _noop() -> None:
        return None

    confirms.request("unlock", "Unlock the front door", {"door": "front"}, _noop)
    done = await pulse.tick()
    assert any(item.get("cue") == "whisper" for item in done)
    assert seen and seen[0]["on"] is True
    assert await _light(home, "kitchen") == before
    assert await pulse.tick() == []  # same pending gate does not whisper again
    _untouched(home)
    assert home.locks["front"]["locked"] is True  # the gate is waiting; Room Pulse never unlocked


async def test_reminder_whisper_and_cooldown(pulse: RoomPulse, home: GuardHome, clock) -> None:  # type: ignore[no-untyped-def]
    await home.set_light("kitchen", on=False, brightness=10, color="red")
    before = await _light(home, "kitchen")
    await _enable(pulse)
    await pulse.save({"cooldown_s": 90})
    await pulse.on_reminder(Event("reminder.fired", {"id": 7, "kind": "reminder", "text": "Call the plumber"}))
    assert await _light(home, "kitchen") == before
    await pulse.on_reminder(Event("reminder.fired", {"id": 8, "kind": "reminder", "text": "Take the bins"}))
    assert pulse.last.get("cue") == "whisper"
    # second reminder inside the cooldown does not pulse again; last cue stays the first whisper
    first_at = pulse.last["at"]
    clock.advance(timedelta(seconds=10))
    await pulse.on_reminder(Event("reminder.fired", {"id": 9, "kind": "reminder", "text": "Stand up"}))
    assert pulse.last["at"] == first_at
    clock.advance(timedelta(seconds=90))
    await pulse.on_reminder(Event("reminder.fired", {"id": 10, "kind": "reminder", "text": "Water the plants"}))
    assert pulse.last["at"] != first_at
    await pulse.on_reminder(Event("reminder.fired", {"id": 11, "kind": "timer", "text": "Tea"}))
    assert await _light(home, "kitchen") == before
    _untouched(home)


async def test_quiet_hours_skip_automatic_cues(pulse: RoomPulse, home: GuardHome, clock) -> None:  # type: ignore[no-untyped-def]
    await home.set_light("living_room", on=True, brightness=50, color="warm")
    await home.set_light("porch", on=False, brightness=20, color="warm")
    desk = await _light(home, "living_room")
    door = await _light(home, "porch")
    await _enable(pulse)
    clock.freeze(NIGHT)
    pulse.google = Calendar([_event("late", NIGHT + timedelta(minutes=3))])
    confirms = ConfirmationManager()
    pulse.confirmations = confirms

    async def _noop() -> None:
        return None

    confirms.request("send", "Send the draft", {}, _noop)
    assert pulse.quiet() is True
    assert await pulse.tick() == []
    assert await _light(home, "living_room") == desk
    assert await _light(home, "porch") == door
    await pulse.on_reminder(Event("reminder.fired", {"id": 1, "kind": "reminder", "text": "Night"}))
    assert await _light(home, "kitchen") == {"on": False, "brightness": 80, "color": "warm"}
    _untouched(home)


async def test_quiet_hours_restore_an_on_air_hold(pulse: RoomPulse, home: GuardHome, clock, db) -> None:  # type: ignore[no-untyped-def]
    await home.set_light("porch", on=True, brightness=70, color="blue")
    before = await _light(home, "porch")
    focus = FocusMode(db, clock)
    pulse.focus = focus
    await _enable(pulse)
    await focus.start(45)
    await pulse.tick()
    assert (await _light(home, "porch"))["color"] == "orange"
    clock.freeze(NIGHT)
    done = await pulse.tick()
    assert any(item.get("cue") == "restore" for item in done)
    assert await _light(home, "porch") == before
    _untouched(home)


async def test_shutdown_and_disable_restore_holds(pulse: RoomPulse, home: GuardHome, db, clock) -> None:  # type: ignore[no-untyped-def]
    await home.set_light("porch", on=False, brightness=15, color="purple")
    before = await _light(home, "porch")
    focus = FocusMode(db, clock)
    pulse.focus = focus
    await _enable(pulse)
    await focus.start(20)
    await pulse.tick()
    assert db.get_setting(HOLD_KEY)
    await pulse.stop()
    assert await _light(home, "porch") == before
    await pulse.save({"on": True})
    await pulse.tick()
    await pulse.save({"on": False})
    assert await _light(home, "porch") == before
    _untouched(home)


async def test_refuses_locks_garage_and_shared_roles(pulse: RoomPulse, home: GuardHome) -> None:
    with pytest.raises(ValueError, match="isn't a light"):
        await pulse.save({"on": True, "desk": "front", "accent": "kitchen", "door": "porch"})
    with pytest.raises(ValueError, match="isn't a light"):
        await pulse.save({"on": True, "desk": "garage", "accent": "kitchen", "door": "porch"})
    with pytest.raises(ValueError, match="three different"):
        await pulse.save({"on": True, "desk": "kitchen", "accent": "kitchen", "door": "porch"})
    with pytest.raises(PermissionError):
        await pulse.snapshot("front")
    _untouched(home)
    assert home.light_rooms == []


async def test_preview_requires_on_and_restores(pulse: RoomPulse, home: GuardHome) -> None:
    await home.set_light("living_room", on=True, brightness=44, color="green")
    before = await _light(home, "living_room")
    await _enable(pulse)
    result = await pulse.preview("meeting")
    assert result["ok"] is True and result["restored"]["brightness"] == 44
    assert await _light(home, "living_room") == before
    await pulse.preview("whisper")
    await pulse.preview("on_air")
    assert (await _light(home, "porch"))["color"] == "warm"  # preview on-air puts the bulb back
    _untouched(home)


async def test_api_off_by_default_toggle_and_preview(settings, clock) -> None:  # type: ignore[no-untyped-def]
    clock.freeze(NOON)
    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    client = TestClient(TestServer(create_app(basil)))
    await client.start_server()
    try:
        page = await (await client.get("/api/room-pulse")).json()
        assert page["on"] is False
        denied = await client.post("/api/room-pulse/preview", json={"cue": "meeting"})
        assert denied.status == 400
        saved = await (await client.post("/api/room-pulse", json={"on": True})).json()
        assert saved["on"] is True and saved["desk"] == "living_room"
        home = basil.hardware.home
        await home.set_light("living_room", on=True, brightness=41, color="purple")
        before = dict((await home.get_state())["rooms"]["living_room"]["light"])
        basil.roompulse.sleep = _nosleep
        preview = await (await client.post("/api/room-pulse/preview", json={"cue": "meeting"})).json()
        assert preview["ok"] is True
        assert dict((await home.get_state())["rooms"]["living_room"]["light"]) == before
        locks = (await home.get_state())["locks"]
        garage = (await home.get_state())["garage"]
        assert locks["front"]["locked"] is True and garage["open"] is False
        bad = await client.post("/api/room-pulse", json={"desk": "front"})
        assert bad.status == 400
        await client.post("/api/room-pulse", json={"on": False})
        assert (await (await client.get("/api/room-pulse")).json())["on"] is False
        assert KEY == "roompulse"
    finally:
        await client.close()
        await basil.stop()
