from __future__ import annotations

from basil.integrations.weather import Weather, describe, shape

RAW = {
    "current": {"time": "2026-11-26T13:00", "temperature_2m": 34.6, "apparent_temperature": 26.2,
                "weather_code": 3, "wind_speed_10m": 9.9},
    "hourly": {"time": ["2026-11-26T12:00", "2026-11-26T13:00", "2026-11-26T14:00"],
               "temperature_2m": [34.0, 34.6, 35.3], "weather_code": [3, 3, 71],
               "precipitation_probability": [0, 5, 40]},
    "daily": {"time": ["2026-11-26"], "weather_code": [3], "temperature_2m_max": [35.5], "temperature_2m_min": [24.2],
              "precipitation_probability_max": [10], "sunrise": ["2026-11-26T07:10"], "sunset": ["2026-11-26T16:21"]},
}


def test_shape_starts_hours_at_now_and_labels_codes() -> None:
    out = shape(RAW)
    assert out["now"] == {"temp_f": 34.6, "feels_f": 26.2, "wind_mph": 9.9, "label": "Overcast", "icon": "cloud",
                          "time": "2026-11-26T13:00"}
    assert [h["time"][11:16] for h in out["hours"]] == ["13:00", "14:00"]
    assert out["hours"][1]["icon"] == "snow" and out["hours"][1]["precip_pct"] == 40
    assert out["days"][0]["sunset"] == "2026-11-26T16:21" and out["days"][0]["high_f"] == 35.5
    assert describe(None) == ("—", "cloud") and describe(95)[1] == "storm"


async def test_weather_tool_answers_from_the_local_forecast() -> None:
    import time

    from basil.integrations.weather import register_weather_tools
    from basil.skills.registry import ToolContext, ToolRegistry

    w = Weather("44.9", "-89.7")
    w._cache = (time.time(), shape(RAW))  # cached: no network in tests
    registry = ToolRegistry()
    register_weather_tools(registry, w)
    out = (await registry.execute("local_weather", {}, ToolContext())).data
    assert out["now"]["temp_f"] == 34.6 and out["now"]["label"] == "Overcast"
    assert out["next_hours"][1]["label"] == "Light snow" and out["days"][0]["high_f"] == 35.5
    assert "icon" not in out["next_hours"][0]  # trimmed to what's worth saying


async def test_disabled_without_coordinates() -> None:
    w = Weather("", "")
    assert not w.enabled and (await w.get())["available"] is False


async def test_an_old_forecast_stands_in_only_for_hours_on_the_same_day(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from datetime import datetime

    from basil.integrations import weather

    def offline() -> None:
        raise OSError("offline")

    noon = datetime(2026, 11, 26, 12, 0).timestamp()
    monkeypatch.setattr(weather.time, "time", lambda: noon)
    w = Weather("44.9", "-89.7", session_factory=offline)
    w._cache = (noon - 3600, shape(RAW))
    assert (await w.get())["stale"] is True
    for age_h in (4, 24):
        w._cache = (noon - age_h * 3600, shape(RAW))
        assert (await w.get())["available"] is False


async def test_a_failed_fetch_waits_before_asking_again(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from basil.integrations import weather

    asks = []

    def offline() -> None:
        asks.append(1)
        raise OSError("offline")

    at = [1_000_000.0]
    monkeypatch.setattr(weather.time, "time", lambda: at[0])
    w = Weather("44.9", "-89.7", session_factory=offline)
    assert (await w.get()) == {"available": False, "reason": "OSError"}
    at[0] += weather.RETRY_S - 1
    assert (await w.get()) == {"available": False, "reason": "OSError"} and len(asks) == 1
    at[0] += 2
    await w.get()
    assert len(asks) == 2
