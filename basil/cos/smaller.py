"""'Make it smaller': split a task or plan step into 3–6 physical steps with honest time estimates.

One tap in the HUD (or "Basil, make it smaller") sends the title, plus any note, to Claude with a strict
JSON schema and returns steps like "Open the clerk's email and find the signature range (3 min)". The first
step is always tiny, so starting is easy. Results are cached per item, so a second tap is instant and free;
"again" asks fresh. No generic advice ("take a break", "stay focused") makes it through: only actions.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
from typing import Any

log = logging.getLogger(__name__)

SCHEMA = {
    "type": "object",
    "properties": {"steps": {"type": "array", "items": {
        "type": "object",
        "properties": {"text": {"type": "string"}, "minutes": {"type": "integer"}},
        "required": ["text", "minutes"], "additionalProperties": False}}},
    "required": ["steps"], "additionalProperties": False,
}
SYSTEM = (
    "You break one of the user's tasks into 3 to 6 small, physical next actions, in order. Each step is one "
    "concrete thing he does with his hands or eyes (open, find, write, call, print, drive to), starting with "
    "a verb, under 15 words, with an honest estimate in minutes. The first step takes 5 minutes or less so "
    "starting is easy. Use the details given (names, places, forms); don't invent facts he hasn't given, and "
    "if a detail is unknown make finding it a step. No advice, motivation, breaks, or 'stay focused' steps.")
FLUFF = re.compile(r"\b(take a (short )?break|stay focused|reward yourself|celebrate|breathe|stay positive|"
                   r"you('ve| have) got this|believe in yourself)\b", re.I)


def _text_of(message: Any) -> str:
    content = message.get("content") if isinstance(message, dict) else getattr(message, "content", [])
    return "".join((b.get("text") if isinstance(b, dict) else getattr(b, "text", "")) or ""
                   for b in content or [] if (b.get("type") if isinstance(b, dict) else getattr(b, "type", "")) == "text")


def clean_steps(raw: list[Any]) -> list[dict[str, Any]]:
    out = []
    for s in raw or []:
        if not isinstance(s, dict):
            continue
        text = " ".join(str(s.get("text") or "").split()).rstrip(".")
        if not text or FLUFF.search(text):
            continue
        try:
            minutes = int(s.get("minutes") or 0)
        except (TypeError, ValueError):
            minutes = 0
        out.append({"text": text[:140], "minutes": max(1, min(240, minutes or 5))})
    return out[:6]


class Breakdown:
    def __init__(self, db: Any, brain: Any, model: str = "") -> None:
        self.db = db
        self.brain = brain
        self.model = model
        self.times: Any = None  # StepTimes: The user's real step minutes (set by the app)

    def _learned(self, out: dict[str, Any], cached: bool) -> dict[str, Any]:
        """The saved split with today's learned minutes (applied on the way out, never saved)."""
        if self.times is not None:
            steps = self.times.adjust(out["steps"])
            out = {**out, "steps": steps, "total_min": sum(s["minutes"] for s in steps)}
        return {**out, "cached": cached}

    @staticmethod
    def _key(title: str, key: str = "") -> str:
        return "smaller." + hashlib.sha1((key or title.strip().lower()).encode()).hexdigest()[:16]

    def cached(self, title: str, key: str = "") -> dict[str, Any] | None:
        try:
            raw = self.db.get_setting(self._key(title, key), "")
            return json.loads(raw) if raw else None
        except json.JSONDecodeError:
            return None

    async def split(self, title: str, context: str = "", key: str = "", force: bool = False) -> dict[str, Any]:
        title = " ".join(str(title or "").split())
        if not title:
            raise ValueError("say what to make smaller")
        if not force and (hit := self.cached(title, key)):
            return self._learned(hit, True)
        if self.brain is None or not getattr(self.brain, "available", False):
            raise RuntimeError("Making it smaller needs the Anthropic API key")
        prompt = f"Task: {title}" + (f"\nDetails: {context[:1500]}" if context.strip() else "")
        from ..brain.replies import cut_off, room

        kwargs: dict[str, Any] = {
            "model": self.model or getattr(getattr(self.brain, "settings", None), "model", "") or "claude-opus-5-5",
            # the steps as JSON, plus room for the model to think first (it always does, and that counts)
            "max_tokens": room(2000), "system": SYSTEM, "messages": [{"role": "user", "content": prompt}],
            "output_config": {"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}},
        }
        async with self.brain.client.beta.messages.stream(**kwargs) as stream:
            message = await stream.get_final_message()
        ledger = getattr(self.brain, "ledger", None)
        if ledger is not None:
            try:
                ledger.record(kwargs["model"], message.get("usage") if isinstance(message, dict)
                              else getattr(message, "usage", None), "smaller")
            except Exception:  # noqa: BLE001
                log.debug("usage ledger record failed", exc_info=True)
        stop = message.get("stop_reason") if isinstance(message, dict) else getattr(message, "stop_reason", "")
        if stop == "refusal":
            raise RuntimeError("Claude declined to split that one")
        if cut_off(message):  # not "add a detail": the answer ran out of room
            raise RuntimeError("That one came back cut off. Try again")
        try:
            steps = clean_steps(json.loads(_text_of(message) or "{}").get("steps") or [])
        except json.JSONDecodeError:
            steps = []
        if len(steps) < 2:
            raise RuntimeError("That didn't split into useful steps. Try adding a detail")
        out = {"title": title, "steps": steps, "total_min": sum(s["minutes"] for s in steps)}
        self.db.set_setting(self._key(title, key), json.dumps(out))
        return self._learned(out, False)


def as_note(result: dict[str, Any]) -> str:
    """The steps as a checklist note: '1. Open the email (3 min)'."""
    return "\n".join(f"{i}. {s['text']} ({s['minutes']} min)" for i, s in enumerate(result["steps"], 1))


def register_smaller_tools(registry: Any, breakdown: Breakdown) -> None:
    from ..skills.registry import Tool, obj_schema

    async def make_it_smaller(a: dict[str, Any], c: Any) -> Any:
        return await breakdown.split(str(a.get("title") or ""), str(a.get("details") or ""),
                                     force=bool(a.get("again")))

    registry.register(Tool("make_it_smaller", "Split a task or plan step into 3-6 small physical steps with time "
                                              "estimates, first step under 5 minutes. Use when the user says \"make it "
                                              "smaller\", \"break this down\" or seems stuck starting something.",
                           obj_schema({"title": {"type": "string"}, "details": {"type": "string"},
                                       "again": {"type": "boolean", "description": "ignore the saved split"}},
                                      ["title"]),
                           make_it_smaller, category="tasks", timeout_s=60))
