"""The demo house: 60 made-up days in the simulated home, so someone with no hardware can feel it straight away.

Nothing here is stored or pretends to be the person's own home: the card calls it a sample. The habits are found and
tried by the same code that reads a real home. Taking one makes a real rule, in the simulated house only.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from ..automations.rule import WEEKDAYS
from . import finder, homes
from .homes import Home, Routine

SAMPLE = Home("sample", "the demo house", ("kitchen", "living_room", "bedroom", "porch"), (
    Routine("enter", 400, (("kitchen", True),), list(WEEKDAYS), 9, 0.93, room="kitchen"),
    Routine("sun", 0, (("porch", True),), wobble=6, p=0.95, hold=240),
    Routine("after", 1365, (("living_room", False),), wobble=12, p=0.92, room="bedroom")),
    stray=0.35, trip=0, restarts=0)
SEEDS = (2, 9, 15, 8, 10)
ORDER = ("kitchen", "living_room", "porch")


def offers(senses: Any, now: datetime) -> list[dict[str, Any]]:
    """The sample home's habits up to today, the easiest to picture first, each with its evidence and its week's dry
    run. The made-up days fall differently on every calendar, so the first of a few that shows all three is used."""
    local = now.astimezone(homes.TZ)
    rooms = {r: r.replace("_", " ").capitalize() for r in SAMPLE.rooms}
    best: list[dict[str, Any]] = []
    for seed in SEEDS:
        events = homes.build(SAMPLE, seed, start=local.date() - timedelta(days=homes.DAYS))
        found = finder.find(events, local, lat=homes.LAT, lon=homes.LON, rooms=rooms)
        by_light = {h.parts[0][0]: h.out() for h in reversed(found) if h.parts[0][0] in ORDER}
        out = [{**by_light[room], "at": now.timestamp(), "dry": senses._dry(by_light[room], events, local, rooms)}
               for room in ORDER if room in by_light]
        out = [o for o in out if o["dry"]["ran"]]
        if len(out) == len(ORDER) and out[0]["hits"] < out[0]["chances"] \
                and "walking in" in out[0]["says"] and "weekend" not in out[1]["says"]:
            return out
        best = max(best, out, key=len)
    return best


async def play(home: Any, rule: dict[str, Any]) -> None:
    """Show it: set the simulated lights the way they were just before, then let the rule's own action happen."""
    lights = [a for a in rule["actions"] if a["type"] == "light"]
    for a in lights:
        await home.set_light(a["room"], on=not a.get("on", True), source="demo")
    for a in lights:
        await home.set_light(a["room"], on=bool(a.get("on", True)), source="demo")
