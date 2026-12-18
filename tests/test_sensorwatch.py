"""A quiet motion or door sensor is named once (Home Assistant is mocked)."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any

from basil import setup
from basil.cos import sensorwatch

NOW = datetime(2026, 12, 10, 12, tzinfo=timezone.utc)
MAP = {"rooms": {"gym": {"motion": "binary_sensor.gym"}, "kitchen": {"motion": "binary_sensor.kitchen"},
                 "_note": "x"},
       "doors": {"back": "binary_sensor.back", "front_door": "binary_sensor.front"}}


def _s(eid: str, hours_ago: float, state: str = "off") -> dict[str, Any]:
    return {"entity_id": eid, "state": state, "attributes": {},
            "last_changed": (NOW - timedelta(hours=hours_ago)).isoformat()}


def test_old_and_unavailable_sensors_are_named_and_fresh_ones_are_not() -> None:
    states = [_s("binary_sensor.gym", 72), _s("binary_sensor.kitchen", 1),
              _s("binary_sensor.back", 3, "unavailable"), _s("binary_sensor.front", 0.2, "unavailable"),
              _s("binary_sensor.unmapped", 500)]
    found = sensorwatch.silent(states, MAP, NOW)
    assert sorted(found) == ["binary_sensor.back", "binary_sensor.gym"]  # a 12-minute blip stays quiet
    assert found["binary_sensor.gym"].startswith("The gym motion sensor has reported nothing since ")
    assert found["binary_sensor.back"].startswith("The back door sensor has been unavailable")


def test_when_every_sensor_is_quiet_nobody_is_singled_out() -> None:
    assert sensorwatch.silent([_s("binary_sensor.gym", 72), _s("binary_sensor.kitchen", 80)], MAP, NOW) == {}


async def test_named_on_the_first_day_only_until_it_comes_back(tmp_path, db, monkeypatch) -> None:
    path = tmp_path / "map.json"
    path.write_text(json.dumps(MAP), encoding="utf-8")
    states = [_s("binary_sensor.gym", 72), _s("binary_sensor.kitchen", 1)]

    async def fake_states(url: str, token: str) -> list[dict[str, Any]]:
        return states

    monkeypatch.setattr(setup, "ha_states", fake_states)
    watch = sensorwatch.SensorWatch(db, SimpleNamespace(ha_url="http://ha", ha_token="t", ha_entity_map=path))
    first = await watch.heads_up(NOW)
    assert [i["key"] for i in first] == ["sensor:silent:binary_sensor.gym"]
    assert await watch.heads_up(NOW)  # still showing the same day
    states[1] = _s("binary_sensor.kitchen", -23)  # tomorrow, the kitchen is still reporting
    assert await watch.heads_up(NOW + timedelta(days=1)) == []
    states[0] = _s("binary_sensor.gym", -24)  # it came back
    assert await watch.heads_up(NOW + timedelta(days=1)) == []
    states[1] = _s("binary_sensor.kitchen", -99)
    assert await watch.heads_up(NOW + timedelta(days=5))  # quiet again: named again


async def test_without_home_assistant_there_is_nothing(db) -> None:
    watch = sensorwatch.SensorWatch(db, SimpleNamespace(ha_url="", ha_token="", ha_entity_map=""))
    assert await watch.heads_up(NOW) == []


def _b(eid: str, name: str, state: str) -> dict[str, Any]:
    return {"entity_id": eid, "state": state, "attributes": {"friendly_name": name, "device_class": "battery"}}


def test_only_batteries_under_15_count_and_never_the_phone() -> None:
    states = [_b("sensor.gym_battery", "Gym motion battery", "12"), _b("sensor.door_battery", "Back door battery", "15"),
              _b("binary_sensor.remote_battery", "Remote battery", "on"),
              _b("sensor.pixel_9_battery_level", "Pixel 9 Battery level", "4"),
              _b("sensor.odd", "Odd battery", "unknown")]
    low, fine = sensorwatch.batteries(states, [["Garage", ["sensor.gym_battery"]]])
    assert low == {"sensor.gym_battery": "The Gym motion battery in the Garage is at 12%.",
                   "binary_sensor.remote_battery": "The Remote battery is low."}
    assert fine == set()  # 15 to 24% is neither low nor recovered


async def test_a_low_battery_is_said_once_until_it_is_replaced(db, monkeypatch) -> None:
    level = ["12"]

    async def fake_states(url: str, token: str) -> list[dict[str, Any]]:
        return [_b("sensor.gym_battery", "Gym motion battery", level[0])]

    async def no_areas(url: str, token: str) -> list[list[Any]]:
        raise PermissionError("not an admin")

    monkeypatch.setattr(setup, "ha_states", fake_states)
    monkeypatch.setattr(setup, "ha_areas", no_areas)
    watch = sensorwatch.SensorWatch(db, SimpleNamespace(ha_url="http://ha", ha_token="t", ha_entity_map=""))
    assert [i["text"] for i in await watch.heads_up(NOW)] == ["The Gym motion battery is at 12%."]
    level[0] = "16"  # wobbles up, then down again
    await watch.heads_up(NOW + timedelta(days=1))
    level[0] = "11"
    assert await watch.heads_up(NOW + timedelta(days=2)) == []
    level[0] = "100"
    await watch.heads_up(NOW + timedelta(days=3))
    level[0] = "9"
    assert await watch.heads_up(NOW + timedelta(days=90))
