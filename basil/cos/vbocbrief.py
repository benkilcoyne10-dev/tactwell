"""VBOC call follow-through (BACKLOG §1): one paragraph for Dana, led by what the user wants (leads and funding).

Plain code from the user's own offer page: his edited words go in as written, and nothing is invented. Basil only
drafts; booking the call and sending anything stay the user's.
"""
from __future__ import annotations

from ..localpack import L

import re
from typing import Any

CALL = re.compile(L(r"\b(vboc|msbc|dana)\b"), re.I)  # a meeting that gets the brief in its prep card
ASK = re.compile(L(r"\b(?:vboc|msbc|dana)(?: call)? brief\b|\bbrief for (?:dana|vboc|msbc)\b"), re.I)


def brief(page: dict[str, Any]) -> str:
    """The paragraph. An offer part counts only once the user has edited it and left no bracketed blank in it."""
    own = []
    for key in ("audience", "promise"):
        part = page.get(key) or {}
        text = str(part.get("text") or "").strip()
        if part.get("edited") and text and "[" not in text:
            own.append(text if text[-1] in ".!?" else text + ".")
    clients = int((page.get("evidence") or {}).get("clients") or 0)
    if clients:
        own.append(f"I have {clients} {'person' if clients == 1 else 'people'} on my client board so far.")
    return " ".join([
        L("Dana, what I'm looking for from VBOC and MSBC is leads and funding: ways to reach my first clients, and "
        "funding I can apply for."),
        "Acme Coaching is my veteran-owned strength coaching business in the Springfield area, not launched yet: "
        "coached sessions with every lift logged, starting with a two-week trial.",
        *own,
    ])


def register_vboc_tools(registry: Any, offer: Any) -> None:
    from ..skills.registry import Tool, obj_schema

    async def vboc_brief(a: dict[str, Any], c: Any) -> Any:
        return {"brief": brief(offer.page()), "note": "A draft for the user to read or send himself. Give it as written; "
                                                      "don't add facts about him or the business."}

    registry.register(Tool("vboc_brief", L("The one-paragraph brief for Dana ahead of the user's VBOC / MSBC call: what he "
                           "wants (leads and funding) and what Acme Coaching is, from his offer page. Draft only."),
                           obj_schema({}), vboc_brief, category="info"))
