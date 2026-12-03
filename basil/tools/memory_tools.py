"""Model-facing memory tools: remember, recall, forget, list memories, learned routines."""
from __future__ import annotations

import asyncio
import re
from typing import Any

from ..memory.store import KINDS, MemoryStore
from ..skills.registry import Tool, ToolContext, ToolRegistry, obj_schema

SECRET_PATTERNS = [
    re.compile(r"\b(?:\d[ -]?){13,19}\b"),  # card numbers
    re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),  # US SSN
    re.compile(r"\b(password|passcode|pin code|my pin is|cvv|security code)\b", re.IGNORECASE),
    re.compile(r"\b(sk-ant-|sk-|AKIA)[A-Za-z0-9_\-]{8,}"),  # API keys
]


def looks_secret(text: str) -> bool:
    return any(p.search(text) for p in SECRET_PATTERNS)


def register_memory_tools(registry: ToolRegistry, memory: MemoryStore, convo_search: Any = None) -> None:
    async def remember(a: dict[str, Any], c: ToolContext) -> Any:
        if looks_secret(a["content"]):
            return {"saved": False, "reason": "That looks like a password, card number, ID number or key. "
                                              "Basil doesn't store those."}
        source = "user" if c.source in ("chat", "voice", "hud", "cli") else c.source
        provenance = a.get("provenance", "stated")
        if c.source not in ("chat", "voice", "hud", "cli", "user"):
            provenance = "inferred"  # nothing outside the user's own words counts as stated
        memory_id = memory.remember(a["content"], kind=a.get("kind", "fact"), tags=a.get("tags"),
                                    importance=float(a.get("importance", 0.5)), source=source,
                                    provenance=provenance)
        status = memory.get(memory_id)["status"]
        return {"saved": True, "id": memory_id, "provenance": provenance, "status": status}

    async def recall(a: dict[str, Any], c: ToolContext) -> Any:
        return memory.recall(a["query"], k=int(a.get("k", 5)), kinds=a.get("kinds"))

    async def forget(a: dict[str, Any], c: ToolContext) -> Any:
        return {"forgotten": memory.forget(int(a["id"]))}

    async def list_memories(a: dict[str, Any], c: ToolContext) -> Any:
        return memory.list(a.get("kind"), limit=int(a.get("limit", 50)))

    async def list_routines(a: dict[str, Any], c: ToolContext) -> Any:
        found = memory.learn_routines()
        return {"routines": found, "note": "Learned from what you do by hand at about the same time on 3+ days."}

    specs = [
        ("remember", "Save something the user told you (stated) or a guess (inferred). Save a durable fact, preference, rule or note about the user or the house.",
         obj_schema({"content": {"type": "string", "minLength": 2, "maxLength": 2000},
                     "kind": {"type": "string", "enum": ["fact", "preference", "note"]},
                     "provenance": {"type": "string", "enum": ["stated", "inferred"],
                                    "description": "stated = the user said it; inferred = you worked it out "
                                                   "(stays a proposal until they confirm)"},
                     "tags": {"type": "array", "items": {"type": "string"}},
                     "importance": {"type": "number", "minimum": 0, "maximum": 1}}, ["content"]), remember, False),
        ("recall", "Search saved memories by meaning.",
         obj_schema({"query": {"type": "string", "minLength": 1}, "k": {"type": "integer", "minimum": 1, "maximum": 20},
                     "kinds": {"type": "array", "items": {"type": "string", "enum": list(KINDS)}}}, ["query"]),
         recall, True),
        ("forget", "Delete a memory by id (when the user asks you to forget it).",
         obj_schema({"id": {"type": "integer"}}, ["id"]), forget, False),
        ("list_memories", "List saved memories, newest first.",
         obj_schema({"kind": {"type": "string", "enum": list(KINDS)},
                     "limit": {"type": "integer", "minimum": 1, "maximum": 200}}), list_memories, True),
        ("list_routines", "Find and list routines learned from the user's habits (e.g. lights off at 23:00).",
         obj_schema(), list_routines, True),
    ]
    if convo_search is not None:
        async def search_conversations(a: dict[str, Any], c: ToolContext) -> Any:
            days = a.get("days")
            moments = await asyncio.to_thread(convo_search.search, a["query"], k=int(a.get("k", 5)),
                                              days=int(days) if days else None)  # the first search embeds it all
            return {"moments": moments,
                    "note": "The user's words and your answers from past chats and voice, best match first. Quote them; "
                            "if nothing fits, say you didn't find it rather than guessing."}

        specs.append(("search_conversations",
                      "Search everything the user and you have said in past chats and voice, by meaning and words. Use it "
                      "for 'what did I say/decide about X', 'when did we talk about Y', or to check what you told him.",
                      obj_schema({"query": {"type": "string", "minLength": 2},
                                  "k": {"type": "integer", "minimum": 1, "maximum": 10},
                                  "days": {"type": "integer", "minimum": 1, "maximum": 3650,
                                           "description": "only the last N days"}}, ["query"]),
                      search_conversations, True))
    for name, description, schema, handler, skill_ok in specs:
        registry.register(Tool(name, description, schema, handler, category="memory", skill_callable=skill_ok))
