"""A tool so Basil can switch which brain answers the user (Systems → Brain), optionally until morning."""
from __future__ import annotations

import json
from datetime import timedelta
from typing import Any

KEYS = {"chat": "brain.mode", "background": "brain.background"}
UNTIL_KEY, BEFORE_KEY = "brain.until", "brain.before"
MORNING_HOUR = 6


def setting(db: Any, key: str, now: Any) -> str:
    """The brain setting, with a "rest of the night" switch undone once its time has passed."""
    until = db.get_setting(UNTIL_KEY, "") or ""
    if until and now.isoformat() >= until:
        try:
            before = json.loads(db.get_setting(BEFORE_KEY, "{}") or "{}")
        except ValueError:
            before = {}
        for k in KEYS.values():
            db.set_setting(k, before.get(k, "claude"))
        db.set_setting(UNTIL_KEY, "")
    return db.get_setting(key, "") or "claude"


def morning(now: Any) -> Any:
    at = now.replace(hour=MORNING_HOUR, minute=0, second=0, microsecond=0)
    return at if at > now else at + timedelta(days=1)


def register_brain_tools(registry: Any, db: Any, clock: Any, bus: Any, local_ready: Any) -> None:
    from ..security import PERSON_SOURCES
    from ..skills.registry import Tool, obj_schema

    async def switch(a: dict[str, Any], c: Any) -> Any:
        if getattr(c, "source", "") not in PERSON_SOURCES:
            return {"error": "only the user switches the brain"}
        brain, scope = str(a.get("brain") or ""), str(a.get("scope") or "both")
        if brain not in ("claude", "local") or scope not in ("chat", "background", "both"):
            return {"error": "brain is claude or local; scope is chat, background or both"}
        if brain == "local" and not await local_ready():
            return {"error": "the local brain isn't ready (Ollama isn't answering), so nothing changed"}
        now = clock.now()
        setting(db, KEYS["chat"], now)  # settle an expired switch before reading what to restore
        keys = [KEYS[k] for k in (("chat", "background") if scope == "both" else (scope,))]
        until = ""
        if a.get("until_morning"):
            if not db.get_setting(UNTIL_KEY, ""):  # a second switch keeps the first one's restore point
                db.set_setting(BEFORE_KEY, json.dumps({k: db.get_setting(k, "") or "claude" for k in KEYS.values()}))
            until = morning(now).isoformat()
        elif db.get_setting(UNTIL_KEY, ""):  # a permanent switch cancels a pending revert
            db.set_setting(UNTIL_KEY, "")
        for k in keys:
            db.set_setting(k, brain)
        if until:
            db.set_setting(UNTIL_KEY, until)
        out = {"mode": setting(db, KEYS["chat"], now), "background": setting(db, KEYS["background"], now),
               "until": until or None}
        await bus.publish("brain.mode", {k: out[k] for k in ("mode", "background")})
        return {**out, "changed": scope}

    registry.register(Tool(
        "switch_brain",
        "Switch which brain answers: 'local' (the model on this PC, free) or 'claude'. scope: chat (the user's own "
        "turns), background (jobs nobody waits on) or both. until_morning=true puts it back at 6 AM. Only when the user asks.",
        obj_schema({"brain": {"type": "string", "enum": ["claude", "local"]},
                    "scope": {"type": "string", "enum": ["chat", "background", "both"]},
                    "until_morning": {"type": "boolean"}}, ["brain"]),
        switch, category="system", skill_callable=False))
