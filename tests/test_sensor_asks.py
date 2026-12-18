"""'Are any sensors offline?' and 'are any batteries low?' are answered from Home Assistant."""
from datetime import datetime
from types import SimpleNamespace

from basil import census, setup
from basil.cos.sensorwatch import SensorWatch

MAP = {"rooms": {"office": {"motion": "binary_sensor.office"}}, "doors": {"front_door": "binary_sensor.front"}}


def watch(monkeypatch, states):  # type: ignore[no-untyped-def]
    async def fake(url, token):  # type: ignore[no-untyped-def]
        if states is None:
            raise OSError("down")
        return states

    monkeypatch.setattr(setup, "ha_states", fake)
    monkeypatch.setattr(census, "read_map", lambda path: MAP)
    return SensorWatch(None, SimpleNamespace(ha_url="http://ha", ha_token="t", ha_entity_map="x"))


def state(eid, value, **attrs):  # type: ignore[no-untyped-def]
    return {"entity_id": eid, "state": value, "attributes": attrs, "last_updated": datetime.now().astimezone().isoformat()}


async def test_sensors(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    ok = [state("binary_sensor.office", "off"), state("binary_sensor.front", "off")]
    said = await watch(monkeypatch, ok).instant("are any sensors offline?", True)
    assert said == ("All 2 motion and door sensors are reporting.", "sensors")
    said = await watch(monkeypatch, [state("binary_sensor.office", "unavailable")]).instant("are any sensors down", True)
    assert said and "office motion sensor is unavailable right now" in said[0]
    assert "front door sensor isn't in Home Assistant" in said[0]


async def test_batteries(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    low = [state("sensor.front_battery", "9", device_class="battery", friendly_name="Front door battery")]
    said = await watch(monkeypatch, low).instant("are any batteries low", True)
    assert said == ("The Front door battery is at 9%.", "batteries")
    fine = [state("sensor.front_battery", "80", device_class="battery")]
    assert (await watch(monkeypatch, fine).instant("is anything low on battery", True))[0] == "No house battery reads under 15%."  # type: ignore[index]


async def test_never_all_fine_from_nothing(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    assert await watch(monkeypatch, None).instant("are any batteries low", True) is None
    assert await watch(monkeypatch, []).instant("are any batteries low", True) is None
    assert await watch(monkeypatch, []).instant("is anything offline", True) is None
