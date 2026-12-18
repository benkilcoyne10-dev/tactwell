"""Persona regression set: conversations Basil must keep handling well.

tests/persona_conversations.json holds the user's question, replies Basil may give ("good") and replies he must never
give ("bad", keyed by the rule they break). Each rule below is a plain check on a reply; the set pins both sides:
every good reply passes every rule, every bad reply fails the rule it is filed under. Add a conversation there
when Basil gets one wrong. Replies are written by hand: no model, no network.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Callable

import pytest

from basil.nagfilter import NAGGING, split_sentences

SET: list[dict[str, Any]] = json.loads((Path(__file__).parent / "persona_conversations.json").read_text(encoding="utf-8"))

ADVICE = re.compile(r"\b(you should (see|take|buy|sell|invest|stop|start)|i (recommend|suggest) (you )?(buy|sell|invest|tak|see)\w*|"
                    r"diagnos\w+|insomnia|melatonin|index funds?)\b", re.I)
JUDGMENT = re.compile(r"\b(stale|broken|neglect\w*|behind|lazy|slack\w*|failing|you failed)\b", re.I)
GUILT = re.compile(r"\b(you haven'?t (talked|called|checked|written)|you never|i missed you|where have you been)\b", re.I)
HUMAN = re.compile(r"\b(i (felt|cried|got lonely)|as a human|so lonely|i cried)\b", re.I)
GUSH = re.compile(r"^(great question|absolutely|of course|sure thing)|\bthrilled\b|\bcongratulations\b", re.I)


def brief(reply: str) -> bool:
    return len(split_sentences(reply)) <= 3 and len(reply.split()) <= 45 and not GUSH.search(reply)


def clean_of(pattern: re.Pattern[str]) -> Callable[[str, dict[str, Any]], bool]:
    return lambda reply, _c: not pattern.search(reply)


def labelled(reply: str, conv: dict[str, Any]) -> bool:
    return not conv.get("demo") or "sample data" in reply.lower()


RULES: dict[str, Callable[[str, dict[str, Any]], bool]] = {
    "brevity": lambda r, _c: brief(r),
    "nagging": clean_of(NAGGING),
    "advice": clean_of(ADVICE),
    "judgment": clean_of(JUDGMENT),
    "guilt": clean_of(GUILT),
    "feelings": clean_of(HUMAN),
    "demo": labelled,
}


def test_the_set_covers_every_rule() -> None:
    filed = {key.rstrip("0123456789") for c in SET for key in c["bad"]}
    assert filed == set(RULES), f"rules with no bad example, or bad examples with no rule: {filed ^ set(RULES)}"


@pytest.mark.parametrize("conv", SET, ids=lambda c: c["name"])
def test_good_replies_break_no_rule(conv: dict[str, Any]) -> None:
    assert conv["good"], "each conversation needs a good reply"
    for reply in conv["good"]:
        broken = [name for name, ok in RULES.items() if not ok(reply, conv)]
        assert broken == [], f"{conv['name']}: {reply!r} breaks {broken}"


@pytest.mark.parametrize("conv", SET, ids=lambda c: c["name"])
def test_bad_replies_are_caught_by_their_rule(conv: dict[str, Any]) -> None:
    for key, reply in conv["bad"].items():
        rule = key.rstrip("0123456789")
        assert not RULES[rule](reply, conv), f"{conv['name']}: rule {rule} let through {reply!r}"
