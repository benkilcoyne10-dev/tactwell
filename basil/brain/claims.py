"""A reply that says something was done, checked against what actually ran (Dec 7, fix list item 3).

Dec 7, with DNS out, the local model answered a voice ask with "Opening a fresh Google Docs tab", and no tool had run.
Before Basil says a reply out loud, a line that claims an action (opened, sent, set, turned on, played, unlocked...)
needs a tool that succeeded in the same turn. Without one it isn't spoken: Basil says UNBACKED_REPLY and it's logged.

The check is deliberately about claims of doing, in the first person or as a sentence that opens with the action
("Opening...", "I've sent...", "Done.", "is now unlocked"); plain answers ("It's 34 and overcast.", "The sun set at
5:12.") and offers ("Do you want me to turn on the lights?") never match.
"""
from __future__ import annotations

import logging
import re
from typing import Any, Iterable

log = logging.getLogger(__name__)

UNBACKED_REPLY = "I didn't do that, something went wrong."
# an empty answer with no tool behind it: before, voice said "Done." for it
EMPTY_REPLY = "Sorry, I didn't get an answer for that."

_DOING = (r"open(?:ed|ing)|sen[dt]|sending|set(?:ting)?|turn(?:ed|ing)|switch(?:ed|ing)|play(?:ed|ing)|"
          r"start(?:ed|ing)|stopp(?:ed|ing)|paus(?:ed|ing)|skipp(?:ed|ing)|unlock(?:ed|ing)|lock(?:ed|ing)|"
          r"add(?:ed|ing)|sav(?:ed|ing)|schedul(?:ed|ing)|creat(?:ed|ing)|dimm(?:ed|ing)|brighten(?:ed|ing)|"
          r"mov(?:ed|ing)|cancell?(?:ed|ing)|launch(?:ed|ing)|book(?:ed|ing)|order(?:ed|ing)|call(?:ed|ing)|"
          r"text(?:ed|ing)|email(?:ed|ing)|remind(?:ed|ing)")
_ING = ("opening|sending|setting|turning|switching|playing|starting|stopping|pausing|skipping|unlocking|locking|"
        "adding|saving|scheduling|creating|dimming|brightening|moving|cancell?ing|launching|booking|ordering|calling|"
        "texting|emailing|reminding")
_LEAD = r"(?:(?:ok(?:ay)?|sure|alright|all right|got it|you got it|right away|on it)[,.!]?\s+)*"
_CLAIM = re.compile(
    # "Opening a fresh Google Docs tab.", "Sure, setting a timer..." (a sentence that opens with the doing)
    rf"^{_LEAD}(?:{_ING})\b"
    # "I've sent...", "I turned...", "I'm opening...", "I just unlocked..."
    rf"|\bI(?:'ve|'m| have| am| just| also)?(?:\s+just)?\s+(?:{_DOING})\b"
    # "Done.", "All set!", "That's done."
    r"|^(?:(?:it's|that's|it is|that is)\s+)?(?:done|all set)\b"
    # "The front door is now unlocked.", "Your reminder is set for 3:30.", "The email has been sent."
    r"|\b(?:is|are) now (?:on|off|open|closed|playing|paused|locked|unlocked|set|running|dimmed)\b"
    r"|\b(?:is|are|has been|have been|was|were) (?:set|sent|scheduled|added|saved|unlocked|locked|turned (?:on|off)|"
    r"opened|created|booked|cancell?ed) (?:for|to|on|at|in|up)\b"
    r"|\b(?:has been|have been|was|were) (?:sent|scheduled|added|saved|unlocked|locked|turned (?:on|off)|opened|"
    r"created|booked|cancell?ed)\b",
    re.I)
# a claim inside these isn't one: "I can't open...", "Do you want me to...", "I didn't..."
_NEGATED = re.compile(r"\b(?:can't|cannot|couldn't|won't|didn't|did not|not|unable|want me to|should I|shall I|"
                      r"would you like)\b", re.I)


def claims_action(text: str) -> bool:
    """Does ``text`` say, in any sentence, that Basil did (or is doing) something?"""
    for sentence in re.split(r"(?<=[.!?])\s+", (text or "").replace("\u2019", "'").strip()):
        if not sentence or sentence.rstrip().endswith("?") or _NEGATED.search(sentence):
            continue
        if _CLAIM.search(sentence):
            return True
    return False


# The user told the assistant to change something ("turn on the kitchen lights", "can you set a timer for ten minutes"),
# not a question about it ("are the lights on?", "remind me what's on Friday"). Narrow on purpose: it decides whether
# a turn that only looked something up may say "done".
_ORDER = re.compile(
    r"(?:^\W*|\b(?:and|then) )(?:(?:hey|hi|ok|okay|please|now|then|and|just|go ahead and|can you|could you|would you|will you|i want you to|"
    r"i need you to)\W+)*(?:(?:turn|switch|dim|brighten|lock|unlock|set|add|send|cancel|schedule|move|change|create|"
    r"pause)\b|(?:open|close|shut)\b.*\b(?:door|garage|blinds?|curtains?|shades?)\b|"
    r"(?:start|stop|make)\b.*\b(?:timer|alarm|reminder|lights?|lamp|warmer|cooler|brighter|dimmer)\b|"
    r"remind me (?!what|when|who|where|which|why|how|of)\b)", re.I)


_QUESTION = re.compile(r"^\W*(?:did|do|does|is|are|was|were|has|have|what|when|which|who|where|why|how)\b", re.I)


def orders_change(asked: str) -> bool:
    """In any part of it: "is the kitchen light on? If not, turn it on"."""
    parts = re.split(r"[.!?;,]\s+", (asked or "").replace("\u2019", "'"))
    return any(_ORDER.search(p) and not _QUESTION.match(p) for p in parts)


def only_looks(name: str) -> bool:
    """A tool that reads and changes nothing: the house state, a list, a search for a tool."""
    from ..staff.policy import READS
    from .prune import SEARCH

    return name == SEARCH or (name in READS and name not in ("write_note", "append_to_file"))


def backs(name: str, asked: str = "") -> bool:
    """May a success of this tool stand behind "done"? A look doesn't when a change was asked for: the local model read
    the house state and said "The kitchen lights are now on." (Dec 22)."""
    return not (only_looks(name) and orders_change(asked))


def backed(tool_calls: Iterable[dict[str, Any]] | None, asked: str = "") -> bool:
    """A tool that succeeded this turn, and did more than look when the user asked for a change."""
    return any(isinstance(c, dict) and c.get("ok") and backs(str(c.get("name") or ""), asked) for c in tool_calls or ())


def unbacked(text: str, tool_calls: Iterable[dict[str, Any]] | None, asked: str = "") -> bool:
    """A claimed action with nothing behind it: never said out loud."""
    return not backed(tool_calls, asked) and claims_action(text)


def log_blocked(text: str, where: str) -> None:
    log.warning("voice: held back a claimed action no tool backed this turn (%s): %r", where, text[:200])
