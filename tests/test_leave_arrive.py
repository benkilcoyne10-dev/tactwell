"""Leaving and arriving on the presence state, in the user's house: the downstairs bulbs and the office lamp (plug 4) go off
when he leaves, one private push only if a door reads open, the lamp back on when he comes home after dark. Unknown
does nothing; locks, the garage, the alarm and cameras are only read. The 13 logged "away" spells (Nov 29 to Dec 10)
are replayed through presence and this together."""
from __future__ import annotations

import pytest

from basil.autonomy.leave_arrive import LeaveArrive
from basil.events import Event, EventBus
from basil.hal.homeassistant import HomeAssistantHome
from tests.test_presence_replay import SPELLS, TRIPS, _lan, _replay  # noqa: F401 - _lan: the home LAN fixture

BULBS = ["light.office_wiz_a20", "light.office_wiz_a19_2", "light.living_room_wiz_a19_3", "light.living_room_wiz_a19_4"]
OFF = [("light", "turn_off", BULBS), ("switch", "turn_off", "switch.p4")]
LAMP_ON = [("switch", "turn_on", "switch.p4")]


class Notes:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str, bool]] = []

    async def notify(self, kind, text, speak=True, **_):  # type: ignore[no-untyped-def]
        self.sent.append((kind, text, speak))


def _user_house(calls: list, dark: bool = True, front: str = "off", lights: str = "on", lamp: str = "on"):  # type: ignore[no-untyped-def]
    """The HA house with the user's map (bulbs only downstairs, plug 4 the office lamp); every service call is recorded
    and, like the real thing, changes the state it names."""
    home = HomeAssistantHome(EventBus(), "http://ha.test", "t", {
        "rooms": {"kitchen": {"motion": "binary_sensor.kitchen_motion"}, "living_room": {"light": BULBS}},
        "locks": {}, "house_mode": "input_select.house_mode", "garage": "cover.garage_door",
        "switches": {"plug 2": "switch.p2", "plug 4": "switch.p4"},
        "doors": {"front": "binary_sensor.front_door_contact", "garage_entry": "binary_sensor.garage_entry_door_contact"},
        "leave_off": {"living_room": "downstairs lights", "plug 4": "office lamp"}, "arrive_on": {"plug 4": "office lamp"}})
    home.states = {e: {"entity_id": e, "state": lights, "attributes": {"brightness": 64}} for e in BULBS}
    home.states.update({e: {"entity_id": e, "state": v, "attributes": {}} for e, v in {
        "switch.p2": "on", "switch.p4": lamp, "input_select.house_mode": "home", "cover.garage_door": "closed",
        "binary_sensor.front_door_contact": front, "binary_sensor.garage_entry_door_contact": "off",
        "sun.sun": "below_horizon" if dark else "above_horizon"}.items()})

    async def call_service(domain, service, data):  # type: ignore[no-untyped-def]
        calls.append((domain, service, data.get("entity_id")))
        for e in data.get("entity_id") if isinstance(data.get("entity_id"), list) else [data.get("entity_id")]:
            home.states[e]["state"] = "on" if service == "turn_on" else "off"

    home.call_service = call_service
    return home


def _changed(state: str, previous: str) -> Event:
    return Event(topic="presence.changed", data={"state": state, "previous": previous})


async def test_leaving_turns_the_downstairs_bulbs_and_the_lamp_off_quietly() -> None:
    calls: list = []
    notes = Notes()
    out = await LeaveArrive(EventBus(), _user_house(calls), notes).on_presence(_changed("away", "home"))
    assert calls == OFF and out["switched"] == ["living_room", "plug 4"]
    assert notes.sent == []  # every door reads shut: no push


async def test_leaving_with_a_door_open_sends_one_private_push() -> None:
    calls: list = []
    notes = Notes()
    await LeaveArrive(EventBus(), _user_house(calls, front="on"), notes).on_presence(_changed("away", "home"))
    assert notes.sent == [("presence", "You're out and the front door reads open.", False)]  # pushed, never spoken
    assert not any(c[0] in ("lock", "cover", "alarm_control_panel", "camera") for c in calls)  # doors are only read


async def test_arriving_after_dark_turns_the_lamp_on_and_nothing_else() -> None:
    calls: list = []
    await LeaveArrive(EventBus(), _user_house(calls, lights="off", lamp="off"), Notes()).on_presence(_changed("home", "away"))
    assert calls == LAMP_ON  # the kitchen-motion welcome (HA) still does the bulbs


async def test_arriving_in_daylight_changes_nothing() -> None:
    calls: list = []
    await LeaveArrive(EventBus(), _user_house(calls, dark=False, lamp="off"), Notes()).on_presence(_changed("home", "away"))
    assert calls == []


@pytest.mark.parametrize("state,previous", [("unknown", "home"), ("unknown", "away"), ("home", "unknown"),
                                            ("away", "unknown")])
async def test_unknown_does_nothing(state, previous) -> None:  # type: ignore[no-untyped-def]
    calls: list = []
    notes = Notes()
    assert await LeaveArrive(EventBus(), _user_house(calls, front="on"), notes).on_presence(_changed(state, previous)) is None
    assert calls == [] and notes.sent == []


async def test_the_settings_switch_turns_it_off() -> None:
    calls: list = []
    la = LeaveArrive(EventBus(), _user_house(calls), Notes())
    la.enabled = False
    await la.on_presence(_changed("away", "home"))
    assert calls == []


async def test_only_listed_plugs_switch_without_the_user() -> None:
    home = _user_house([])
    with pytest.raises(PermissionError):
        await home.set_switch("plug 2", False, source="presence")  # not listed for leaving or arriving
    with pytest.raises(PermissionError):
        await home.set_switch("plug 4", False, source="autonomous")  # listed, but only presence may


@pytest.mark.parametrize("spell", SPELLS, ids=[s["label"] for s in SPELLS])
async def test_the_logged_spells(spell, bus, clock, db, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    calls: list = []
    home = _user_house(calls)
    LeaveArrive(bus, home, Notes()).attach()

    async def back_in(event):  # type: ignore[no-untyped-def]
        if event.data["state"] == "home":  # the user back in: the kitchen-motion welcome (HA) turns the bulbs on
            home.states.update({e: {**home.states[e], "state": "on"} for e in BULBS})

    bus.subscribe("presence.changed", back_in)
    spans = await _replay(spell, bus, clock, db, monkeypatch)
    offs = [c for c in calls if c[1] == "turn_off"]
    ons = [c for c in calls if c[1] == "turn_on"]
    assert len(offs) == 2 * len(spans)  # the bulbs and the lamp, once for each time he was really out
    assert len(ons) == len([s for s in spans if len(s) == 2 and s[1] <= spell["back"] + 5])  # lamp on each return
    if spell["label"] in TRIPS:
        assert offs[:2] == OFF
    elif not spans:
        assert calls == []  # Dec 3 x3, Dec 10: the phone asleep in the house never darkened it
