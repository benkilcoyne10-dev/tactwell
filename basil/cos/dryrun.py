""""What would you do if I said …": name the action a sentence would start, and start nothing. No model call.

It only matches the sentence against the same patterns the instant answers use; it never calls a handler, so no
tool, timer, light or message can run from here. Anything that unlocks, opens, sends, pays or arms is refused
outright, even as a dry run, so the answer can't be mistaken for a go-ahead.
"""
from __future__ import annotations

import re
from typing import Any

from . import instant as ins

_ASK = re.compile(r"^what (?:would|will) you do (?:if|when|were) i (?:said|say|asked|ask|told you|tell you)(?: you)?(?: to)?[:,]? *(?P<s>.+)$"
                  r"|^(?:what|which) (?:would|will) (?:you|that) (?:do|run|happen) (?:with|for) [\"“']?(?P<s2>.+)$", re.I)
# never dry-run these: the answer would sound like permission
_NO = re.compile(r"\b(?:unlock|un-lock|open|disarm|arm|send|text|email|e-mail|message|call|dial|pay|buy|order|purchase|"
                 r"transfer|post|delete|erase|wipe|lock|doors?|garage|alarm)\b", re.I)


def _clean(s: str) -> str:
    return ins._norm(s.strip().strip("\"“”'‘’ ")).strip("\"“”' ")


def describe(sentence: str) -> str | None:
    """What the sentence would do, in one line, or None when none of the instant patterns recognise it."""
    t = ins._worded(ins._said_sum(_clean(sentence)))
    if not t:
        return None
    for rx in ins._TIMER_SET:
        m = rx.match(t)
        if m:
            label = (m.groupdict().get("label") or "").strip()
            return f"start a {m.group('dur').lower()} {label + ' ' if label else ''}timer".replace("  ", " ")
    for rx in ins._REMIND:
        m = rx.match(t)
        if m:
            when = (m.groupdict().get("when") or "").strip()
            return f"set a reminder to {m.group('what').strip()}" + (f" for {when}" if when else "")
    if ins._ASKING.match(t) or ins._LATER.search(t):
        return None  # a question or a delay goes to the brain
    for rx in ins._LIGHTS:
        m = rx.match(t)
        if m:
            g = m.groupdict()
            room = (g.get("room1") or g.get("room2") or "").strip().lower()
            where = f"the {room} lights" if room else "the lights"
            if g.get("pct") is not None:
                return f"set {where} to {min(100, int(g['pct']))} percent"
            return f"turn {where} {(g.get('on') or 'on').lower()}"
    m = ins._THERMO.match(t)
    if m:
        return f"set the thermostat to {m.group('deg')} degrees"
    m = ins._PLUG.match(t)
    if m:
        name = (m.group("name") or m.group("name2")).strip().lower()
        return f"turn the {name} {(m.group('on') or m.group('on2')).lower()}"
    return None


async def instant(text: str, person: bool) -> tuple[str, str] | None:
    m = _ASK.match(text.strip(" .?!"))
    if not person or not m:
        return None
    said = m.group("s") or m.group("s2") or ""
    if _NO.search(said) and not re.match(r"^[\"“']?remind me\b", said.strip(), re.I):  # a reminder's text is only text
        return ("I won't practise that one: anything that unlocks, opens, sends or pays only happens when you ask "
                "for it for real, and I ask you to confirm."), "dry_run"
    did = describe(said)
    if did is None:
        return ("I can't tell from the words alone. I'd hand that one to my brain, and I can't practise that "
                "without running it."), "dry_run"
    return f"I'd {did}. I haven't done it.", "dry_run"


def register(inst: Any) -> None:
    inst.extras.append(instant)
