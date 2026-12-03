"""Reading a Claude reply the way the 5.x models send it.

Claude's 5.x models think before they answer, by default (Opus 5.5 can't turn it off), and that thinking counts toward
``max_tokens``. The reply's first block is then a thinking block, whose text is empty unless a summary was asked for.
Nov 29: the voice follow-up check asked Haiku 5.5 for one word under a cap of 4 tokens and got a lone thinking block
back, and "no text" was read as "yes, that was for Basil". The same trap sat under every small call here: a weekly
summary capped at 350 tokens, a diary entry at 400, a JSON draft at 700. So, for every call that isn't the main chat:

* ``room(n, effort)`` is the ``max_tokens`` for about ``n`` tokens of answer: the answer plus room to think first;
* ``text_of(reply)`` reads the text blocks only, never ``content[0]``;
* ``cut_off(reply)`` says the reply stopped at ``max_tokens``: half an answer, not something to save or act on.

A bigger cap costs nothing by itself (only tokens actually written are billed), and at effort "low" the thinking is
short. Non-streaming calls stay at or under 8,000 so the SDK never refuses one as too long to wait for.
"""
from __future__ import annotations

from typing import Any

# room for the thinking in front of the answer, by output_config.effort
THINKING_ROOM = {"low": 1500, "medium": 4000, "high": 8000}


def _get(obj: Any, key: str, default: Any = None) -> Any:
    return obj.get(key, default) if isinstance(obj, dict) else getattr(obj, key, default)


def room(answer_tokens: int, effort: str = "low") -> int:
    """``max_tokens`` for a reply of about ``answer_tokens`` of text at this effort."""
    return int(answer_tokens) + THINKING_ROOM.get(effort, THINKING_ROOM["medium"])


def text_of(reply: Any, sep: str = "") -> str:
    """The reply's words: its text blocks joined, with thinking, tool calls and anything else left out. Works on the
    SDK's objects and on plain dicts (a batch result, a test's fake)."""
    parts = []
    for block in _get(reply, "content", None) or []:
        kind = _get(block, "type", None)
        if kind in (None, "", "text"):  # a fake's bare {"text": ...} counts; a thinking block has no "text" at all
            piece = _get(block, "text", "")
            if piece:
                parts.append(str(piece))
    return sep.join(parts).strip()


def stop_of(reply: Any) -> str:
    return str(_get(reply, "stop_reason", "") or "")


def cut_off(reply: Any) -> bool:
    """The reply ran into ``max_tokens``: the words stop mid-thought, or never started."""
    return stop_of(reply) == "max_tokens"
