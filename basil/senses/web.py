"""The Senses card's routes. There only when the app has the automations engine or runs the demo house.

``GET    /api/senses``              on or off, what is kept, the open offer, rules that keep being undone
``POST   /api/senses/on`` ``/off``  start or stop noticing
``POST   /api/senses/answer``       {"answer": yes | no | mine}: take the offer (the rule is saved and switched on),
                                    never hear it again, or never hear about that light again
``POST   /api/senses/settle``       {"id", "choice": adjust | stop | leave}: a rule that keeps being undone
``DELETE /api/senses/events``       the delete button: everything kept so far
``GET    /api/senses/sample``       the demo house's 60 made-up days
``POST   /api/senses/sample/take``  {"n"}: make that one a rule in the simulated house and show it happening
"""
from __future__ import annotations

import asyncio
import re
from collections.abc import Callable
from typing import Any

from aiohttp import web

from ..automations.engine import NotFound
from ..automations.rule import Refused
from ..automations.web import _body, _error
from . import sample
from .service import ANSWERS


def install(app: web.Application, basil: Any, own_code: Callable[[web.Request], bool] = lambda _: False) -> bool:
    senses = basil.senses
    if senses is None:
        return False
    demo = bool(getattr(basil.hardware, "simulated", False))
    made: dict[str, Any] = {}  # the sample, worked out once a day

    def press(handler: Any) -> Any:
        """A button only a person presses."""
        async def guarded(request: web.Request) -> web.Response:
            if own_code(request):
                return _error("a command or skill the app started is running on this PC; press it again when it's done", 409)
            try:
                return await handler(request)
            except NotFound:
                return _error("That isn't waiting for an answer any more.", 404)
            except PermissionError as exc:
                return _error(str(exc), 409)
            except (Refused, ValueError) as exc:
                return _error(str(exc), 422)
        return guarded

    def page() -> web.Response:
        return web.json_response({**senses.page(), "demo": demo})

    async def get(request: web.Request) -> web.Response:
        return page()

    async def turn_on(request: web.Request) -> web.Response:
        await senses.turn(True)
        return page()

    async def turn_off(request: web.Request) -> web.Response:
        await senses.turn(False)
        return page()

    async def answer(request: web.Request) -> web.Response:
        choice = (await _body(request)).get("answer")
        if choice not in ANSWERS:
            return _error("Answer yes, no or mine.")
        return web.json_response({"rule": await senses.answer(choice)})

    async def settle(request: web.Request) -> web.Response:
        data = await _body(request)
        if data.get("choice") not in ("adjust", "stop", "leave"):
            return _error("Choose adjust, stop or leave.")
        return web.json_response({"rule": await senses.settle(str(data.get("id") or ""), data["choice"])})

    async def wipe(request: web.Request) -> web.Response:
        count = senses.wipe()
        await senses.changed()
        return web.json_response({"deleted": count})

    async def _sample() -> list[dict[str, Any]]:
        if not demo:
            raise web.HTTPNotFound(text='{"error": "only in the demo house"}', content_type="application/json")
        now = senses.clock.now()
        if made.get("day") != now.date():
            made.update(day=now.date(), offers=await asyncio.to_thread(sample.offers, senses, now))
        return list(made["offers"])

    async def sample_get(request: web.Request) -> web.Response:
        rules = [r["rule"]["trigger"] for r in senses.auto.all()]
        return web.json_response({"offers": [{**o, "taken": o["rule"]["trigger"] in rules} for o in await _sample()]})

    async def sample_take(request: web.Request) -> web.Response:
        offers, n = await _sample(), (await _body(request)).get("n")
        if not isinstance(n, int) or isinstance(n, bool) or not 0 <= n < len(offers):
            return _error("No such offer.", 404)
        offer = offers[n]
        if offer["rule"]["trigger"] not in [r["rule"]["trigger"] for r in senses.auto.all()]:
            await senses.take(offer)
        await sample.play(basil.hardware.home, offer["rule"])
        return web.json_response({"ok": True})

    r = app.router
    r.add_get("/api/senses", get)
    r.add_post("/api/senses/on", press(turn_on))
    r.add_post("/api/senses/off", turn_off)
    r.add_post("/api/senses/answer", press(answer))
    r.add_post("/api/senses/settle", press(settle))
    r.add_delete("/api/senses/events", press(wipe))
    r.add_get("/api/senses/sample", sample_get)
    r.add_post("/api/senses/sample/take", press(sample_take))
    return True


_NOTICED = re.compile(r"^(?:so )?(?:what|anything|have you)\b.{0,20}\bnotice(?:d)?(?: about (?:the|my|our) (?:house|home))?"
                      r"(?: lately| recently)?$", re.I)
_ASLEEP = re.compile(r"^is (?:the house|everyone|everybody|anyone) (?:asleep|still up|awake)$", re.I)


def instant(senses: Any) -> Any:
    """ "What have you noticed?" and "is the house asleep?", with no model. It never says which room anyone is in: the
    person asking may not be the person in it. Taking an offer is a press on the card, never a spoken yes."""
    async def answer(text: str, person: bool) -> tuple[str, str] | None:
        t = " ".join(str(text or "").split()).rstrip("?.! ")
        if not person or not (_NOTICED.match(t) or _ASLEEP.match(t)):
            return None
        if not senses.on:
            return None if _NOTICED.match(t) else ("I can't tell. Noticing the house is off.", "senses")
        if _ASLEEP.match(t):
            return ("Probably asleep: the lights are out and nothing is going on." if senses.asleep()
                    else "Probably not asleep."), "senses"
        page = senses.page()
        if page["offer"]:
            return f"{page['offer']['says']} If you want me to take that, it's on the Noticed card.", "senses"
        if page["days_left"]:
            return f"Nothing yet. I need about {page['days_left']} more days of the house to be sure of anything.", "senses"
        return "Nothing new that I'm sure enough of.", "senses"

    return answer
