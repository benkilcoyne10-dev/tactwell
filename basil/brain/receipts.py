"""Offline, what Basil says after doing something comes from code, not from the model (Dec 7 research, round 2:
"honesty cannot be prompted; speak only deterministic execution receipts").

A small local model that just turned a light on can still say it also checked the weather. So while offline, when
a turn ran an action tool, the spoken reply is built here from the tool calls themselves: what ran, with what, and
whether it worked. A turn that only looked something up (the house, the reminders) keeps the model's own words,
which come from those results.
"""
from __future__ import annotations

from typing import Any, Callable

from . import said_when


def _room(args: dict[str, Any]) -> str:
    room = " ".join(str(args.get("room") or "").replace("_", " ").split())
    return room[:1].upper() + room[1:] if room else "The"


def _light(args: dict[str, Any]) -> str:
    room = _room(args)
    if args.get("on") is False or args.get("brightness") == 0:
        return f"{room} light off."
    extra = []
    if args.get("brightness") is not None:
        extra.append(f"at {int(args['brightness'])}%")
    if args.get("color"):
        extra.append(str(args["color"]).strip())
    return f"{room} light on" + (" " + ", ".join(extra) if extra else "") + "."


def _timer(args: dict[str, Any]) -> str:
    seconds = float(args.get("minutes") or 0) * 60 + float(args.get("seconds") or 0)
    if seconds >= 60 and seconds % 60 == 0:
        n = int(seconds // 60)
        span = f"{n} minute{'s' if n != 1 else ''}"
    else:
        n = int(round(seconds))
        span = f"{n} second{'s' if n != 1 else ''}"
    label = str(args.get("label") or "").strip()
    return f"Timer set for {span}" + (f", {label}." if label else ".")


def _reminder(args: dict[str, Any]) -> str:
    text, when = str(args.get("text") or "").strip(), str(args.get("when") or "").strip()
    return f"Reminder set: {text}" + (f", {when}." if when else ".")


# action tools offline, and what each says once it worked
RECEIPTS: dict[str, Callable[[dict[str, Any]], str]] = {
    "set_light": _light,
    "set_house_mode": lambda a: f"House set to {str(a.get('mode') or '').strip() or 'that mode'}.",
    "set_timer": _timer,
    "set_reminder": _reminder,
    "cancel_reminder": lambda a: "Cancelled.",
    "add_task": lambda a: "Added to your tasks.",
    "update_task": lambda a: "Task updated.",
    "remember": lambda a: "Got it, I'll remember that.",
    "write_note": lambda a: "Note saved.",
}
FAILED = "That didn't work: {why}"
ASK_WHEN = "When should I remind you?"
NEEDS_YES = "That needs your yes first."
NOT_OFFERED = "That isn't something I can do right now."


def _why(result: str) -> str:
    first = " ".join(str(result or "").split()).split(". ")[0].strip(" .")
    return (first[:90] or "no answer from it") + "."


def receipt(tool_calls: list[dict[str, Any]]) -> str | None:
    """The spoken reply for a turn that ran action tools, from the calls alone; None when none ran (the model's
    words stand). A call that was refused or failed says so, so nothing is claimed that didn't happen."""
    said: list[str] = []
    reminded = any(c.get("name") == "set_reminder" and c.get("ok") for c in tool_calls)
    for call in tool_calls:
        if call.get("offered") is False:  # named from memory and refused: say so, not the model's made-up answer
            if NOT_OFFERED not in said:
                said.append(NOT_OFFERED)
            continue
        make = RECEIPTS.get(str(call.get("name") or ""))
        if make is None:
            continue
        args = call.get("input") if isinstance(call.get("input"), dict) else {}
        if str(call.get("result") or "").startswith(said_when.ASK):
            if reminded:  # asked for again with a time the user did say
                continue
            line = ASK_WHEN
        elif '"pending_confirmation"' in str(call.get("result") or ""):  # waiting, not done
            line = NEEDS_YES
        elif not call.get("ok"):
            line = FAILED.format(why=_why(call.get("result", "")))
        else:
            try:
                line = make(args)
            except Exception:  # noqa: BLE001 - odd arguments still get an honest line
                line = "Done."
        if line not in said:
            said.append(line)
    return " ".join(said) if said else None
