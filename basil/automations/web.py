"""The Automations card's routes (D16-7 milestone 3). Added by ``install(app, basil)`` only when BASIL_AUTOMATIONS=on
and the app made its automations engine. A command or skill Basil started on this PC can't make, change, try or switch on a rule.

``GET    /api/automations``                 the rules, the last runs and whether the town is set for sun times
``POST   /api/automations``                 {"sentence"}: a new draft rule, read back in plain words (off)
``PUT    /api/automations/{id}``            {"rule"}: an edited rule (off again until a new dry run)
``DELETE /api/automations/{id}``            remove it and its history
``POST   /api/automations/{id}/dry-run``    the last 14 days: when it would have run or been skipped, and why
``POST   /api/automations/{id}/on``         switch on (only after the dry run of exactly this rule)
``POST   /api/automations/{id}/off``        switch off
``GET    /api/automations/history``         recent runs and skips, with why (?rule=id)
``POST   /api/automations/runs/{run}/undo`` put the house back the way the run found it
"""
from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from aiohttp import web

from . import enabled
from .engine import NotFound
from .rule import Refused
from .sun import FALLBACK_TEXT

ID = r"{id:r[0-9a-f]{8}}"


def _error(words: str, status: int = 400) -> web.Response:
    return web.json_response({"error": words}, status=status)


async def _body(request: web.Request) -> dict[str, Any]:
    try:
        data = await request.json()
    except (ValueError, UnicodeDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def install(app: web.Application, basil: Any, own_code: Callable[[web.Request], bool] = lambda _: False) -> bool:
    auto = basil.automations
    if not enabled() or auto is None:
        return False
    r = app.router

    def press(handler: Any) -> Any:
        """A button only a person presses."""
        async def guarded(request: web.Request) -> web.Response:
            if own_code(request):
                return _error("a command or skill the app started is running on this PC; press it again when it's done", 409)
            return await handler(request)
        return guarded

    def _id(request: web.Request) -> str:
        rule_id = request.match_info["id"]
        try:
            auto.get(rule_id)
        except NotFound:
            raise web.HTTPNotFound(text='{"error": "no such rule"}', content_type="application/json") from None
        return rule_id

    async def _preview(rule_id: str) -> dict[str, Any] | None:
        try:
            return dict(await auto.preview(rule_id))
        except (Refused, ValueError, KeyError):
            return None  # a rule that can't be read has nothing to preview; its text says so

    async def listing(request: web.Request) -> web.Response:
        rooms = await auto.rooms()
        rules = auto.all(rooms)
        for item in rules:
            if not item["on"]:  # a draft shows what it reads and what it would do, before anything is switched on
                item["preview"] = await _preview(item["id"])
        return web.json_response({"rules": rules, "history": auto.history(limit=30),
                                  "sun": "" if auto.lat is not None else FALLBACK_TEXT})

    async def create(request: web.Request) -> web.Response:
        data = await _body(request)
        try:
            item = await auto.draft(str(data.get("sentence") or ""), basil.automation_model)
        except Refused as exc:
            return _error(str(exc), 422)
        except ValueError as exc:
            return _error(str(exc))
        await basil.bus.publish("automations.changed", {"id": item["id"]})
        return web.json_response({**item, "preview": await _preview(item["id"])}, status=201)

    async def edit(request: web.Request) -> web.Response:
        rule_id = _id(request)
        data = await _body(request)
        try:
            item = await auto.save(data.get("rule"), "", rule_id)
        except Refused as exc:
            return _error(str(exc), 422)
        except ValueError as exc:
            return _error(str(exc))
        return web.json_response(item)

    async def remove(request: web.Request) -> web.Response:
        auto.delete(_id(request))
        return web.json_response({"ok": True})

    async def dry(request: web.Request) -> web.Response:
        try:
            return web.json_response(await auto.dry_run(_id(request)))
        except (Refused, ValueError) as exc:
            return _error(str(exc), 422)

    async def switch_on(request: web.Request) -> web.Response:
        try:
            return web.json_response(auto.switch(_id(request), True))
        except PermissionError as exc:
            return _error(str(exc), 409)
        except (Refused, ValueError) as exc:
            return _error(str(exc), 422)

    async def switch_off(request: web.Request) -> web.Response:
        return web.json_response(auto.switch(_id(request), False))

    async def history(request: web.Request) -> web.Response:
        rule_id = request.query.get("rule", "")
        return web.json_response({"history": auto.history(rule_id if rule_id.startswith("r") else "", 50)})

    async def undo(request: web.Request) -> web.Response:
        try:
            result = await auto.undo_run(int(request.match_info["run"]))
        except NotFound:
            return _error("That run has nothing to undo.", 404)
        return web.json_response(result)

    r.add_get("/api/automations", listing)
    r.add_post("/api/automations", press(create))
    r.add_get("/api/automations/history", history)
    r.add_post(r"/api/automations/runs/{run:\d{1,12}}/undo", press(undo))
    r.add_put(f"/api/automations/{ID}", press(edit))
    r.add_delete(f"/api/automations/{ID}", press(remove))
    r.add_post(f"/api/automations/{ID}/dry-run", press(dry))
    r.add_post(f"/api/automations/{ID}/on", press(switch_on))
    r.add_post(f"/api/automations/{ID}/off", switch_off)
    return True


_WORD = re.compile(r"[a-z0-9$][a-z0-9$.,'-]*[a-z0-9]|[a-z0-9]")
_SMALL = frozenset("the and for with that this from into then them their have what when your about these those".split())


def in_own_words(sentence: str, user_text: str) -> bool:
    """After outside text this turn: most of the rule's words (and every name and number in it) are the user's."""
    said = set(_WORD.findall(user_text.lower()))
    words = [w for w in _WORD.findall(sentence.lower()) if len(w) > 3 and w not in _SMALL]
    marks = [w for w in _WORD.findall(sentence.lower()) if any(ch.isdigit() or ch in "$@." for ch in w)]
    if not said or not words or any(m not in said for m in marks):
        return False
    return sum(w in said for w in words) * 2 >= len(words)


def drafted(item: dict[str, Any], preview: dict[str, Any]) -> dict[str, Any]:
    """What a draft made by voice or chat hands back: the rule read back, what the house says now, and the next step."""
    return {"reads": item["text"], "now": preview["now"], "would": preview["would"], "if_now": preview["if_now"],
            "note": "Saved as a draft, switched off. Nothing in the house changed. Read the rule back to the user. To "
                    "switch it on they open the House rules card on Today, look at the dry run and press Switch on."}


def spoken(item: dict[str, Any], preview: dict[str, Any]) -> str:
    """The same, as the one thing said aloud."""
    now = " ".join(preview["now"])
    return (f"Here's the rule: {item['text']} {now + ' ' if now else ''}It's a draft and it's off. Nothing changed. "
            "Look at it on the House rules card on Today, and switch it on there.")


_ASKED = re.compile(r"^(?:please )?(?:(?:make|add|create|set up|save) )?(?:a |an |this )?(?:new )?(?:house )?"
                    r"(?:rule|automation)\s*[:,]?\s+(?:that says |that |to )?(?P<s>\S.+)$", re.I)
_BARE = re.compile(r"^(?:if|when|whenever) .+\b(?:(?:notify|alert|warn|ping) me|let me know)\b", re.I)


def instant(auto: Any) -> Any:
    """Said or typed, with no model and no connection: "make a rule: at sunset turn on the porch light", or a plain
    "if the garage door is open past 10 PM, notify me". It only ever saves a draft, switched off."""
    from .parse import NotUnderstood

    async def answer(text: str, person: bool) -> tuple[str, str] | None:
        t = " ".join(str(text or "").split())
        asked = _ASKED.match(t)
        if not person or not (asked or _BARE.match(t)):
            return None
        try:
            item = await auto.draft(asked.group("s") if asked else t)
        except Refused as exc:
            return str(exc), "automation"
        except NotUnderstood as exc:  # a plain sentence that isn't a rule goes on to the model
            return (f"{exc} Try it like: at sunset, turn on the porch light.", "automation") if asked else None
        except ValueError as exc:
            return str(exc), "automation"
        await auto.bus.publish("automations.changed", {"id": item["id"]})
        return spoken(item, await auto.preview(item["id"])), "automation"

    return answer


def register_automation_tools(registry: Any, auto: Any, model_call: Any = None) -> None:
    """``automation``: Basil drafts a rule from the user's own words, or lists rules and their history. It never
    switches a rule on: that is only on the card, after the dry run."""
    from ..security import PERSON_SOURCES
    from ..skills.registry import Tool, obj_schema

    async def automation(a: dict[str, Any], c: Any) -> Any:
        sentence = str(a.get("sentence") or "").strip()
        if sentence:
            if getattr(c, "source", "") not in PERSON_SOURCES:
                return {"error": "only the user makes a rule, in their own words"}
            outside = any(getattr(c, k, False) for k in ("saw_outside", "context_outside")) or bool(
                getattr(c, "read_outside", ()))
            if outside and not in_own_words(sentence, str(getattr(c, "user_text", "") or "")):
                return {"error": "This turn read other people's words, and the user didn't say this rule. "
                                 "Ask them to say it, or to type it on the House rules card."}
            try:
                item = await auto.draft(sentence, model_call)
            except Refused as exc:
                return {"refused": str(exc)}
            except ValueError as exc:
                return {"error": str(exc)}
            await auto.bus.publish("automations.changed", {"id": item["id"]})
            return {"draft": item["id"], **drafted(item, await auto.preview(item["id"]))}
        rooms = await auto.rooms()
        rules = [{"id": i["id"], "reads": i["text"], "on": i["on"], "note": i["note"]} for i in auto.all(rooms)]
        runs = [{"rule": h["rule_id"], "outcome": h["outcome"], "why": h["why"]} for h in auto.history(limit=10)]
        return {"rules": rules, "recent": runs}

    registry.register(Tool(
        "automation", "the user's house rules in plain words. sentence (their own words, e.g. \"when I get home "
        "after dark turn on the hall light\") saves a draft rule, switched off, and reads it back; without sentence, "
        "lists the rules and the recent runs with why. It can't switch a rule on; they do that on the House rules "
        "card after its dry run. Rules never change locks, the garage, the alarm or cameras.",
        obj_schema({"sentence": {"type": "string"}}), automation, category="info", meta={"untrusted": True}))


def sentence_model(brain: Any) -> Any:
    """The model for a sentence the parser can't read: the active model, under the same spending limits as any
    background job (brain/jobs.py ``ask``)."""
    from ..brain import jobs
    from .parse import NotUnderstood

    async def ask(system: str, user: str, max_tokens: int) -> str:
        try:
            return (await jobs.ask(brain, "house_rule", system, user, max_tokens))[0]
        except jobs.NoModel as exc:
            raise NotUnderstood(f"I couldn't read that as a rule, and no model can help right now. {exc}") from exc

    return ask
