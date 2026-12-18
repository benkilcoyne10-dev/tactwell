"""Station intercom: one room is told something; questions and other "tell" asks stay with the brain."""
from __future__ import annotations

from basil.cos.intercom import Intercom


def make(spoken=True):
    said = []

    async def rooms():
        return ["living_room", "office"]

    async def say(text, room):
        said.append((room, text))
        return {"spoken": spoken}

    return Intercom(rooms, say), said


async def test_tells_the_named_room():
    ic, said = make()
    assert await ic.instant("tell the living room that dinner's ready", True) == ("Told the living room.", "intercom")
    await ic.instant("intercom office: come downstairs", True)
    await ic.instant("Announce in the living room to wake up", True)
    assert said == [("living_room", "Dinner's ready"), ("office", "Come downstairs"), ("living_room", "Wake up")]


async def test_says_so_when_nothing_played():
    ic, _ = make(spoken=False)
    assert (await ic.instant("tell the office I'm leaving", True))[0] == "Nothing in the office could play that."


async def test_other_asks_go_to_the_brain():
    ic, said = make()
    for ask in ("tell me a joke", "tell Sam I'm late", "tell the office about the leak",
                "tell the garage hello", "what's the living room temperature"):
        assert await ic.instant(ask, True) is None, ask
    assert await ic.instant("tell the office hi", False) is None  # not the user's own words
    assert said == []


async def test_tells_everyone_on_every_speaker():
    ic, said = make()
    assert await ic.instant("tell everyone dinner is ready", True) == ("Told everyone.", "intercom")
    await ic.instant("announce that the pizza is here", True)
    await ic.instant("announce to the whole house: leaving in five", True)
    assert said == [(None, "Dinner is ready"), (None, "The pizza is here"), (None, "Leaving in five")]


async def test_not_every_announce_is_for_the_speakers():
    ic, said = make()
    for ask in ("announce my launch on Facebook", "tell everyone about the leak", "tell everyone on the team practice moved",
                "announce that"):
        assert await ic.instant(ask, True) is None, ask
    assert said == []
