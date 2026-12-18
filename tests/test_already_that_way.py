"""Asked for what the house already does, Basil says so (research-misheard)."""
from __future__ import annotations

from types import SimpleNamespace

from basil.cos.instant import Instant
from basil.voice import earcons


class Home:
    def __init__(self, on: bool, partly: bool = False) -> None:
        self.light = {"on": on, "brightness": 40, **({"partly": True} if partly else {})}
        self.sent: list[str] = []

    async def get_state(self):  # type: ignore[no-untyped-def]
        return {"rooms": {"den": {"name": "Den", "light": self.light}}, "switches": {"desk_fan": {"on": self.light["on"]}}}

    async def light_ids(self):  # type: ignore[no-untyped-def]
        return ["den"]

    async def set_light(self, room, **kw):  # type: ignore[no-untyped-def]
        self.sent.append(room)

    async def set_switch(self, name, on, source="voice"):  # type: ignore[no-untyped-def]
        self.sent.append(name)


def ask(home: Home):  # type: ignore[no-untyped-def]
    return SimpleNamespace(home=home, undo=None, memory=None, _mode=lambda: "live", _tail=lambda: "")


async def lights(home: Home, on: bool, pct: int | None = None) -> str:
    return await Instant._lights(ask(home), "den", on, pct)  # type: ignore[arg-type]


async def test_already_on_off_or_at_that_level_is_said_and_still_sent() -> None:
    home = Home(on=True)
    reply = await lights(home, True)
    assert reply == "Already on: den." and home.sent == ["den"]
    assert not earcons.is_toggle_reply(reply)  # spoken, not just the done tone
    assert await lights(Home(on=False), False) == "Already off: den."
    assert await lights(Home(on=True), True, 40) == "Already at 40%: den."


async def test_a_real_change_keeps_the_usual_words() -> None:
    assert await lights(Home(on=False), True) == "Lights on: den."
    assert await lights(Home(on=True), False) == "Lights off: den."
    assert await lights(Home(on=True), True, 80) == "Lights at 80%: den."
    assert await lights(Home(on=True, partly=True), True) == "Lights on: den."  # one bulb was off


async def test_a_plug_already_that_way() -> None:
    reply = await Instant._plug(ask(Home(on=True)), "desk fan", True)  # type: ignore[arg-type]
    assert reply == "Already on: desk fan."
    assert not earcons.is_toggle_reply(reply)
    assert await Instant._plug(ask(Home(on=True)), "desk fan", False) == "Desk fan off."  # type: ignore[arg-type]
