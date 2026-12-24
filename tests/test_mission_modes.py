"""Multi-Surface Mission Modes: off by default, snapshot/restore, timers, and safety invariants."""
from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from aiohttp.test_utils import TestClient, TestServer

from basil.clock import Clock
from basil.cos.checkins import Notifier
from basil.cos.mission_modes import ENABLED_KEY, MissionModes, parse
from basil.db import Database
from basil.events import EventBus
from basil.hal.simulator import SimulatedHome, SimulatedSpeakers
from tests.conftest import CHICAGO, FakeAnthropic


class GuardHome(SimulatedHome):
    """Simulator house that fails the test if a mission touches locks, garage, thermostat or alarms."""

    def __init__(self, bus: EventBus, clock: Clock) -> None:
        super().__init__(bus, clock)
        self.forbidden: list[str] = []

    async def set_lock(self, door: str, locked: bool, source: str = "user") -> dict[str, Any]:
        self.forbidden.append(f"set_lock:{door}:{locked}")
        raise AssertionError("mission modes touched a lock")

    async def set_garage(self, open: bool, source: str = "user") -> dict[str, Any]:
        self.forbidden.append(f"set_garage:{open}")
        raise AssertionError("mission modes touched the garage")

    async def set_thermostat(self, target_f: float | None = None, mode: str | None = None,
                             source: str = "user") -> dict[str, Any]:
        self.forbidden.append("set_thermostat")
        raise AssertionError("mission modes touched the thermostat")


def _clock() -> Clock:
    c = Clock("America/Chicago")
    c.freeze(__import__("datetime").datetime(2026, 11, 26, 10, 0, tzinfo=CHICAGO))
    return c


async def _rig(tmp_path, clock: Clock | None = None):
    clock = clock or _clock()
    db = Database(tmp_path / "mm.db")
    bus = EventBus()
    home = GuardHome(bus, clock)
    speakers = SimulatedSpeakers(bus)
    notifier = Notifier(db, bus, clock, speak=None)
    mm = MissionModes(db, bus, clock, home, speakers, notifier=notifier)
    notifier.mission_modes = mm
    # a lived-in desk: mixed lights, house at home, doors locked
    await home.set_light("living_room", on=True, brightness=40, color="warm", source="user")
    await home.set_light("kitchen", on=False, brightness=80, color="white", source="user")
    await home.set_light("bedroom", on=True, brightness=15, color="warm", source="user")
    return mm, home, speakers, notifier, db, clock


async def _lights(home: SimulatedHome) -> dict[str, dict[str, Any]]:
    state = await home.get_state()
    return {room: dict(info["light"]) for room, info in state["rooms"].items() if "light" in info}


def test_parse_commands() -> None:
    assert parse("enable mission modes") == {"action": "enable"}
    assert parse("start workshop for 30 minutes") == {"action": "start", "id": "workshop", "minutes": 30}
    assert parse("call prep")["id"] == "call_prep"
    assert parse("decompress")["id"] == "decompress"
    assert parse("deadline sprint")["id"] == "deadline_sprint"
    assert parse("end mission") == {"action": "exit"}
    assert parse("undo mission") == {"action": "undo"}
    assert parse("sprint") is None  # too easy to say by accident
    assert parse("what's my mission") is None  # life-ambition missions stay separate
    assert parse("unlock the front door") is None


async def test_off_by_default_refuses_start(tmp_path) -> None:
    mm, home, *_ = await _rig(tmp_path)
    assert mm.enabled() is False
    assert mm.status()["enabled"] is False and mm.status()["active"] is False
    before = await _lights(home)
    with pytest.raises(PermissionError, match="off"):
        await mm.start("workshop", "hud")
    assert await _lights(home) == before
    said = await mm.answer("start workshop", "chat")
    assert said and "off" in said.lower()
    assert await _lights(home) == before
    assert mm.db.get_setting(ENABLED_KEY, "") == ""


async def test_only_a_person_enables_or_starts(tmp_path) -> None:
    mm, *_ = await _rig(tmp_path)
    with pytest.raises(PermissionError):
        await mm.set_enabled(True, "scheduler")
    await mm.set_enabled(True, "hud")
    with pytest.raises(PermissionError):
        await mm.start("workshop", "skill")
    assert await mm.answer("start workshop", "autonomous") is None


@pytest.mark.parametrize("mission_id", ["workshop", "call_prep", "decompress", "deadline_sprint"])
async def test_enter_and_exit_each_mission(tmp_path, mission_id: str) -> None:
    mm, home, speakers, notifier, db, clock = await _rig(tmp_path)
    await mm.set_enabled(True, "chat")
    before = await _lights(home)
    mode_before = (await home.get_state())["mode"]
    quiet_before = (notifier.quiet_start, notifier.quiet_end)
    started = await mm.start(mission_id, "hud", minutes=20)
    assert started["active"] and started["id"] == mission_id
    assert mm.snapshot() is not None
    assert mm.snapshot()["lights"]["living_room"] == {"on": True, "brightness": 40, "color": "warm"}
    after = await _lights(home)
    assert after != before  # the mission set lights
    ended = await mm.exit("hud")
    assert ended["active"] is False
    assert await _lights(home) == before
    assert (await home.get_state())["mode"] == mode_before
    assert (notifier.quiet_start, notifier.quiet_end) == quiet_before
    assert home.forbidden == []
    locks = (await home.get_state())["locks"]
    assert all(d["locked"] for d in locks.values())
    assert (await home.get_state())["garage"]["open"] is False


async def test_switch_keeps_the_original_snapshot(tmp_path) -> None:
    mm, home, *_rest, clock = await _rig(tmp_path)
    await mm.set_enabled(True, "hud")
    before = await _lights(home)
    await mm.start("workshop", "hud", minutes=30)
    snap = mm.snapshot()
    await mm.switch("deadline_sprint", "phone", minutes=15)
    assert mm.status()["id"] == "deadline_sprint"
    assert mm.snapshot()["lights"] == snap["lights"]  # still the pre-mission bulbs
    await mm.undo("hud")
    assert await _lights(home) == before


async def test_exact_snapshot_restore_bulbs_policy_and_mode(tmp_path) -> None:
    mm, home, speakers, notifier, db, clock = await _rig(tmp_path)
    await mm.set_enabled(True, "hud")
    await home.set_house_mode("night", source="user")
    before_lights = await _lights(home)
    before_mode = (await home.get_state())["mode"]
    before_policy = {"quiet_start": notifier.quiet_start, "quiet_end": notifier.quiet_end,
                     "notify": "normal"}
    await mm.start("decompress", "hud", minutes=20)
    assert mm.policy()["notify"] == "pause_work"
    assert mm.policy()["pause_phone"] is True
    # someone (or something) changed house mode during the mission: restore still puts night back
    await home.set_house_mode("away", source="user")
    notifier.quiet_start = "21:00"
    snap = mm.snapshot()
    assert snap["mode"] == before_mode
    assert snap["lights"] == {r: {"on": v["on"], "brightness": v["brightness"], "color": v["color"]}
                              for r, v in before_lights.items()}
    assert snap["notify"]["quiet_start"] == before_policy["quiet_start"]
    await mm.exit("hud")
    assert await _lights(home) == before_lights
    assert (await home.get_state())["mode"] == before_mode
    assert notifier.quiet_start == before_policy["quiet_start"]
    assert mm.policy()["notify"] == "normal"
    assert home.forbidden == []


async def test_timer_expiration_auto_restore(tmp_path) -> None:
    mm, home, speakers, notifier, db, clock = await _rig(tmp_path)
    await mm.set_enabled(True, "hud")
    before = await _lights(home)
    await mm.start("workshop", "hud", minutes=10)
    clock.advance(timedelta(minutes=9))
    await mm.tick()
    assert mm.active()
    assert any("Ten minutes left" in line for line in mm.spoken)
    clock.advance(timedelta(minutes=2))
    out = await mm.tick()
    assert out and out["reason"] == "timeout"
    assert mm.active() is False
    assert await _lights(home) == before
    assert home.forbidden == []


async def test_workshop_hushes_speaker_decompress_pauses_phone(tmp_path) -> None:
    mm, home, speakers, notifier, db, clock = await _rig(tmp_path)
    await mm.set_enabled(True, "hud")
    await mm.start("workshop", "hud", minutes=25)
    held = await notifier.notify("email", "A non-urgent note.", speak=False)
    assert held["held_for_quiet"] is True
    urgent = await notifier.notify("smoke", "Smoke in the kitchen", urgent=True, speak=False)
    assert urgent["held_for_quiet"] is False
    await mm.switch("decompress", "hud", minutes=20)
    work = await notifier.notify("task", "File the invoice.", speak=False)
    assert work["held_for_quiet"] is True and work.get("no_push") is True
    await mm.exit("hud")
    free = await notifier.notify("email", "After the mission.", speak=False)
    assert free["held_for_quiet"] is False


async def test_call_prep_pulls_the_next_meeting(tmp_path) -> None:
    mm, home, speakers, notifier, db, clock = await _rig(tmp_path)

    class Cal:
        name = "google"

        async def events(self, start, end):
            return [{"id": "1", "title": "Call with Dana", "start": "2026-11-26T11:00:00-06:00",
                     "end": "2026-11-26T11:30:00-06:00", "description": "Budget and next steps",
                     "location": "Desk", "attendees": ["dana@example.com"], "all_day": False}]

    mm.google = Cal()
    await mm.set_enabled(True, "hud")
    started = await mm.start("call_prep", "hud", minutes=15)
    assert started["dossier"]["title"] == "Call with Dana"
    assert "Budget" in started["dossier"]["agenda"]
    assert "Call with Dana" in speakers.history[-1]["text"]
    await mm.exit("hud")


async def test_call_prep_speaks_on_the_speaker_not_voice(tmp_path) -> None:
    mm, home, speakers, notifier, db, clock = await _rig(tmp_path)
    await mm.set_enabled(True, "hud")
    lights_before = await _lights(home)
    await mm.start("call_prep", "hud", minutes=15)
    assert speakers.history, "call prep queues a spoken prep line on the speaker"
    assert "Call prep" in speakers.history[-1]["text"]
    assert mm.spoken and mm.spoken[-1] == speakers.history[-1]["text"]
    living = (await home.get_state())["rooms"]["living_room"]["light"]
    assert living["on"] and living["brightness"] == 100  # desk falls back to living_room
    await mm.exit("hud")
    assert await _lights(home) == lights_before


async def test_pause_extend_note_and_safety_invariants(tmp_path) -> None:
    mm, home, speakers, notifier, db, clock = await _rig(tmp_path)
    await mm.set_enabled(True, "hud")
    await mm.start("deadline_sprint", "hud", minutes=25)
    paused = await mm.pause("phone")
    assert paused["paused"] is True
    clock.advance(timedelta(minutes=30))
    await mm.tick()
    assert mm.active()  # pause holds the timer
    await mm.resume("phone")
    extended = await mm.extend("phone", 10)
    assert extended["minutes"] == 35
    noted = await mm.note("outline the last section", "phone")
    assert noted["notes"][-1]["text"] == "outline the last section"
    # LightsOnly refuses anything that isn't a light or a house-mode restore
    with pytest.raises(PermissionError):
        await mm.home.set_lock("front", False)
    with pytest.raises(PermissionError):
        await mm.home.set_garage(True)
    await mm.exit("hud")
    assert home.forbidden == []
    state = await home.get_state()
    assert all(d["locked"] for d in state["locks"].values())
    assert state["garage"]["open"] is False


async def test_api_off_by_default_then_round_trip(settings, clock) -> None:
    from basil.app import BasilApp
    from basil.server import create_app

    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    try:
        async with TestClient(TestServer(create_app(basil))) as client:
            page = await (await client.get("/api/mission-modes")).json()
            assert page["enabled"] is False and page["active"] is False
            refused = await client.post("/api/mission-modes", json={"action": "start", "id": "workshop"})
            assert refused.status == 403
            on = await (await client.post("/api/mission-modes", json={"action": "enable"})).json()
            assert on["enabled"] is True
            started = await (await client.post("/api/mission-modes",
                                               json={"action": "start", "id": "workshop", "minutes": 20})).json()
            assert started["active"] and started["id"] == "workshop"
            switched = await (await client.post("/api/mission-modes",
                                                json={"action": "switch", "id": "call_prep"})).json()
            assert switched["id"] == "call_prep"
            ended = await (await client.post("/api/mission-modes", json={"action": "undo"})).json()
            assert ended["active"] is False
            chat = await basil.chat("start decompress", session="mm", source="chat")
            assert chat.get("protocol") and "Decompress" in chat["text"]
            await basil.chat("end mission", session="mm", source="chat")
            off = await (await client.post("/api/mission-modes", json={"action": "disable"})).json()
            assert off["enabled"] is False
    finally:
        await basil.stop()


async def test_chat_enable_and_start_on_simulator(settings, clock) -> None:
    from basil.app import BasilApp

    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    try:
        home = basil.hardware.home
        before = await home.get_state()
        refused = await basil.chat("start workshop", session="mm2", source="chat")
        assert "off" in refused["text"].lower()
        assert (await home.get_state())["rooms"] == before["rooms"]
        on = await basil.chat("enable mission modes", session="mm2", source="chat")
        assert "on" in on["text"].lower()
        started = await basil.chat("start workshop for 20 minutes", session="mm2", source="chat")
        assert "Workshop" in started["text"]
        after = await home.get_state()
        assert after["locks"] == before["locks"] and after["garage"] == before["garage"]
        ended = await basil.chat("undo mission", session="mm2", source="chat")
        assert "snapshot" in ended["text"].lower() or "back" in ended["text"].lower()
        restored = await home.get_state()
        assert restored["rooms"] == before["rooms"]
        assert restored["locks"] == before["locks"]
    finally:
        await basil.stop()
