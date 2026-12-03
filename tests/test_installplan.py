"""The install order: dependencies first, deliveries mark boxes "maybe here", one heads-up when something's ready."""
from __future__ import annotations

from typing import Any

from basil.cos.installplan import ITEMS, InstallPlan


class Packages:
    def __init__(self) -> None:
        self.rows: list[dict[str, Any]] = []

    def arriving(self) -> list[dict[str, Any]]:
        return self.rows


def state(plan: dict[str, Any], key: str) -> str:
    return next(i["state"] for i in plan["items"] if i["key"] == key)


async def test_the_hub_first_then_what_pairs_to_it(db) -> None:  # type: ignore[no-untyped-def]
    said: list[str] = []

    async def notify(text: str) -> None:
        said.append(text)

    pk = Packages()
    ip = InstallPlan(db, pk, notify=notify)
    p = ip.plan()
    assert p["total"] == len(ITEMS) and p["next"] is None and state(p, "ha_green") == "on the way"
    pk.rows = [{"label": "ameriDroid order", "status": "delivered"}, {"label": "Tablets +1", "status": "delivered"},
               {"label": "Security Cameras +6", "status": "shipped"}]
    p = ip.plan()
    assert state(p, "ha_green") == "maybe here" and state(p, "tablet") == "maybe here"
    assert state(p, "cameras") == "on the way"  # shipped isn't here
    line = await ip.on_packages()
    assert line is not None and line.startswith("Home Assistant Green looks like it's here")
    assert await ip.on_packages() is None and len(said) == 1  # one heads-up, not one per scan
    # The user ticks it: the Green is ready (nothing before it); the Zigbee stick waits on it
    p = ip.mark("ha_green", here=True)
    assert p["next"]["key"] == "ha_green" and "homeassistant.local" in p["next"]["step"]
    ip.mark("zigbee", here=True)
    assert state(ip.plan(), "zigbee") == "waiting"
    p = ip.mark("ha_green", installed=True)
    assert state(p, "ha_green") == "installed" and p["installed"] == 1 and p["next"]["key"] == "zigbee"
    # the sensors wait on the plugs (the plugs build the Zigbee mesh first)
    ip.mark("sensors", here=True)
    assert next(i for i in ip.plan()["items"] if i["key"] == "sensors")["needs"] == ["ThirdReality smart plugs (4)"]


def test_unknown_items_are_refused(db) -> None:  # type: ignore[no-untyped-def]
    import pytest

    with pytest.raises(KeyError):
        InstallPlan(db).mark("toaster", here=True)
