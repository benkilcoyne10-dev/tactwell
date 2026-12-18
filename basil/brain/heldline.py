"""A held write says what it's waiting for, in one plain line, and the wait survives a restart.

After a turn reads outside content, a write the user didn't ask for in their own words is held (brain/taint.py; that gate is
untouched here). The model is told to ask the user in one line, but the ask sat inside 2,000-character replies about
safety checks, and the user couldn't tell what their yes would do (Dec 14: two plans took three and four messages to save;
seven of nine GitHub idea plans were never saved at all). Now the reply always ends with the same short line, and
the held calls are kept with the reply in the history, so "yes" after a restart still has them (brain/pickup.py).
"""
from __future__ import annotations

import json
from typing import Any

SHOWN = 4          # calls named in the line; the rest are counted
INPUT_CAP = 6000   # characters of one held call's input kept with the reply
TARGETS = ("path", "title", "name", "file", "topic", "subject")


def waiting(tool_calls: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The calls held this turn that nothing in the turn carried out after all, each once, in order."""
    def key(call: dict[str, Any]) -> str:
        return f"{call.get('name')}:{json.dumps(call.get('input'), sort_keys=True, default=str)}"

    done = {key(c) for c in tool_calls if c.get("ok")}
    out: dict[str, dict[str, Any]] = {}
    for call in tool_calls:
        if call.get("ok") is False and str(call.get("result") or "").startswith("Held:") and key(call) not in done:
            out.setdefault(key(call), {"name": str(call.get("name")), "input": call.get("input")})
    return list(out.values())


def _what(call: dict[str, Any], spoken: bool) -> str:
    words = call["name"].replace("_", " ")
    args = call.get("input") if isinstance(call.get("input"), dict) else {}
    target = next((str(args[k]) for k in TARGETS if isinstance(args.get(k), str) and 0 < len(args[k]) <= 80), "")
    return words if spoken or not target else f"{words} ({target})"


def line(held: list[dict[str, Any]], spoken: bool = False) -> str:
    """"Waiting on your yes: write note (projects/x/plan.md), log decision." Out loud: the actions only."""
    names = list(dict.fromkeys(_what(c, spoken) for c in held))
    more = len(names) - SHOWN
    listed = ", ".join(names[:SHOWN]) + (f" and {more} more" if more > 0 else "")
    return f"Waiting on your yes: {listed}. Say yes and I'll do just that."


def kept(held: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """What goes in the history beside the reply: each held call, its input only while it's small enough to redo."""
    out = []
    for call in held:
        small = len(json.dumps(call.get("input"), default=str)) <= INPUT_CAP
        out.append({"name": call["name"], **({"input": call.get("input")} if small else {})})
    return out
