"""House status in one breath: unusual first, read-only, honest when the house isn't connected."""
from __future__ import annotations

from types import SimpleNamespace

from basil.cos.housestatus import house_line, register_house_status_tools

STATE = {"mode": "home", "locks": {"front": {"name": "Front door", "locked": True}},
         "garage": {"open": False}, "thermostat": {"current_f": 68.4, "target_f": 68, "mode": "heat"},
         "rooms": {"kitchen": {"name": "kitchen", "light": {"on": True}, "motion": False},
                   "office": {"name": "office", "light": {"on": False}, "motion": True}}}
CAMS = [{"id": "porch", "name": "Porch", "online": True}]


def test_all_normal_in_one_sentence() -> None:
    out = house_line(STATE, CAMS)
    assert out["unusual"] == []
    assert out["line"] == "All normal. Doors locked, garage closed, 68° inside, lights on in kitchen, 1 camera up."


def test_power_shows_only_when_the_house_reports_it() -> None:
    assert "drawing" not in house_line(STATE, CAMS)["line"]  # no reading: nothing made up
    assert house_line({**STATE, "power": {"watts": 2350}}, CAMS)["line"].endswith("drawing 2.4 kW, 1 camera up.")
    assert "drawing 640 W" in house_line({**STATE, "power": {"watts": 640}})["line"]


def test_unusual_comes_first() -> None:
    away = {**STATE, "mode": "away", "locks": {"front": {"name": "Front door", "locked": False}},
            "garage": {"open": True}, "thermostat": {"current_f": 61, "target_f": 68, "mode": "heat"}}
    out = house_line(away, [{"id": "porch", "name": "Porch", "online": False}])
    assert out["unusual"] == ["Front door unlocked", "garage open", "motion in the office while you're away",
                              "61° inside against 68° set", "Porch camera offline"]
    assert out["line"].startswith("Heads up: Front door unlocked; garage open;")


def test_offline_house_never_makes_up_a_status() -> None:
    out = house_line({"connected": False, "note": "The house isn't connected yet (Home Assistant isn't set up)."})
    assert out == {"connected": False, "unusual": [],
                   "line": "The house isn't connected yet (Home Assistant isn't set up)."}
    live_note = ("The house isn't connected to Basil yet. Home Assistant itself may be up. There are no "
                 "live readings for lights, locks, the garage, cameras or the temperature, so say that plainly and "
                 "never guess at them.")
    assert house_line({"connected": False, "note": live_note})["line"] == \
        "The house isn't connected to Basil yet."  # not the model's part


async def test_tool_reads_only() -> None:
    from basil.skills.registry import ToolRegistry

    calls: list[str] = []

    class Home:
        async def get_state(self):  # type: ignore[no-untyped-def]
            calls.append("get_state")
            return STATE

        async def set_lock(self, *a, **k):  # type: ignore[no-untyped-def]
            calls.append("set_lock")

    class Cams:
        async def list_cameras(self):  # type: ignore[no-untyped-def]
            raise RuntimeError("no frigate")

    registry = ToolRegistry()
    register_house_status_tools(registry, SimpleNamespace(home=Home(), cameras=Cams()))
    out = await registry.get("house_status").handler({}, SimpleNamespace(source="voice"))
    assert out["line"].startswith("All normal.") and calls == ["get_state"]


async def test_basil_house_is_instant_and_read_only() -> None:
    """ "Basil, house" answers in plain code (an Instant extra), reading the state and nothing else."""
    from basil.cos.housestatus import house_instant
    from basil.cos.instant import _norm

    calls: list[str] = []

    class Home:
        async def get_state(self):  # type: ignore[no-untyped-def]
            calls.append("get_state")
            return STATE

        def __getattr__(self, name):  # any other call (set_lock, open_garage, ...) is recorded as a failure
            calls.append(name)
            raise AssertionError(f"house status must not call {name}")

    class Cams:
        async def list_cameras(self):  # type: ignore[no-untyped-def]
            return CAMS

    instant = house_instant(SimpleNamespace(home=Home(), cameras=Cams()))
    for said in ("Basil, house.", "Hey Basil, house status", "how's the house?", "Is the house okay?",
                 "what's going on at the house", "Basil, house check please"):
        out = await instant(_norm(said), False)  # read-only, so a guest at a station may ask too
        assert out == ("All normal. Doors locked, garage closed, 68° inside, lights on in kitchen, 1 camera up.",
                       "house_status"), said
    for other in ("turn on the house lights", "where's the house shutoff?", "house manual", "lock the house",
                  "open the garage", "the house filter is 16x25x1"):
        assert await instant(_norm(other), True) is None, other
    assert set(calls) == {"get_state"}


async def test_instant_house_is_honest_when_not_connected() -> None:
    from basil.cos.housestatus import house_instant

    class Home:
        async def get_state(self):  # type: ignore[no-untyped-def]
            return {"connected": False, "note": "The house isn't connected yet (Home Assistant isn't set up)."}

    instant = house_instant(SimpleNamespace(home=Home(), cameras=None))
    assert await instant("house", True) == ("The house isn't connected yet (Home Assistant isn't set up).",
                                            "house_status")


async def test_app_wires_the_instant_house(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from basil.app import BasilApp
    from tests.conftest import FakeAnthropic

    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    try:
        said = [await extra("house", True) for extra in basil.instant.extras]
        assert any(s and s[1] == "house_status" for s in said)
    finally:
        await basil.stop()


async def test_a_live_house_with_no_locks_is_never_called_secure(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from types import SimpleNamespace

    from basil.app import BasilApp
    from tests.conftest import FakeAnthropic

    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    try:
        async def state() -> dict:
            return {"connected": True, "locks": {}, "rooms": {}, "garage": {}, "thermostat": {}}

        real, basil.hardware = basil.hardware, SimpleNamespace(home=SimpleNamespace(get_state=state), simulated=False)
        said = str(await basil.status_report())
        assert "secure" not in said and "no locks or doors are connected yet" in said.lower()
    finally:
        basil.hardware = real
        await basil.stop()


def test_door_sensors_count_as_doors():
    from basil.cos.housestatus import house_line
    base = {"rooms": {}, "locks": {}, "garage": {"open": None, "available": False}, "mode": "home"}
    shut = house_line({**base, "doors": {"front": {"name": "Front door", "open": False}}})
    assert "Doors closed" in shut["line"] and not shut["unusual"]
    assert house_line({**base, "doors": {"front": {"name": "Front door", "open": True}}})["unusual"] == ["Front door open"]
