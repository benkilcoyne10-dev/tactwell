"""Undo puts a bulb back to its exact warmth, from the attributes Home Assistant really sends."""
from __future__ import annotations

from typing import Any

from basil.hal.homeassistant import HomeAssistantHome
from basil.undo import UndoJournal, _house_inverse


async def test_undo_restores_the_exact_kelvin(bus, db, monkeypatch) -> None:
    ha = HomeAssistantHome(bus, "http://x", "t", {"rooms": {"office": {"light": "light.office"}}, "locks": {}})
    sent: list[dict[str, Any]] = []

    async def call_service(domain: str, service: str, data: dict[str, Any]) -> None:
        sent.append(data)

    monkeypatch.setattr(ha, "call_service", call_service)

    def house(kelvin: int) -> dict[str, Any]:
        ha.states = {"light.office": {"state": "on", "attributes": {
            "brightness": 128, "color_mode": "color_temp", "color_temp_kelvin": kelvin}}}
        return {"rooms": {"office": {"light": ha._describe("light", "office")}}}

    inverse, _ = _house_inverse(house(2400), house(2700))  # both "warm" by name, still a change
    journal = UndoJournal.__new__(UndoJournal)
    journal.home = ha
    await journal._run_house(inverse)
    assert sent == [{"entity_id": "light.office", "brightness_pct": 50, "color_temp_kelvin": 2400}]
