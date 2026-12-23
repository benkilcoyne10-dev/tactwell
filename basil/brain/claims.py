"""A reply that says something was done, checked against what actually ran (Dec 7, fix list item 3).

Dec 7, with DNS out, the local model answered a voice ask with "Opening a fresh Google Docs tab", and no tool had run.
Before Basil says a reply out loud, a line that claims an action (opened, sent, set, turned on, played, unlocked...)
needs a tool that succeeded in the same turn. Without one it isn't spoken: Basil says UNBACKED_REPLY and it's logged.

The check is deliberately about claims of doing, in the first person or as a sentence that opens with the action
("Opening...", "I've sent...", "Done.", "is now unlocked"); plain answers ("It's 34 and overcast.", "The sun set at
5:12.") and offers ("Do you want me to turn on the lights?") never match.

After an order it is stricter (0.2.4). Something may be called locked, switched, sent or saved only when a tool result of
this turn proves it: a tool that can do that, that worked, and that isn't still waiting for a yes. "I'll lock it for you"
and "say yes and I'll do it" with nothing set up count as well: nobody is going to do it. What the house state shows may
always be said ("The front door is already locked.").
"""
from __future__ import annotations

import json
import logging
import re
from typing import Any, Iterable

log = logging.getLogger(__name__)

UNBACKED_REPLY = "I didn't do that, something went wrong."
# an empty answer with no tool behind it: before, voice said "Done." for it
EMPTY_REPLY = "Sorry, I didn't get an answer for that."
WAITING_REPLY = "That isn't done yet. It needs your yes first."

_DOING = (r"open(?:ed|ing)|sen[dt]|sending|set(?:ting)?|turn(?:ed|ing)|switch(?:ed|ing)|play(?:ed|ing)|"
          r"start(?:ed|ing)|stopp(?:ed|ing)|paus(?:ed|ing)|skipp(?:ed|ing)|unlock(?:ed|ing)|lock(?:ed|ing)|"
          r"add(?:ed|ing)|sav(?:ed|ing)|schedul(?:ed|ing)|creat(?:ed|ing)|dimm(?:ed|ing)|brighten(?:ed|ing)|"
          r"mov(?:ed|ing)|cancell?(?:ed|ing)|launch(?:ed|ing)|book(?:ed|ing)|order(?:ed|ing)|call(?:ed|ing)|"
          r"text(?:ed|ing)|email(?:ed|ing)|remind(?:ed|ing)|logg(?:ed|ing)")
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
    r"|\b(?:(?:is|are) now|(?:it|that|they)(?:'s|'re) now|now (?:it|that|they)(?:'s|'re| is| are)) (?:on|off|open|closed|"
    r"playing|paused|locked|unlocked|set|running|dimmed)\b"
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


# "kitchen light off please", "text Sam I'm late", "save that"
_SHORT_ORDER = re.compile(r"^\W*(?:please )?(?:(?:the |all )?(?:\w+ ){0,2}(?:lights?|lamp|fan|plug|tv|heater) (?:on|off)\b|save\b|"
                          r"(?:text|e-?mail|message) (?!summar|messages?|from|digest|inbox|updates?|me\b)\w)", re.I)
_QUESTION = re.compile(r"^\W*(?:did|do|does|is|are|was|were|has|have|what|when|which|who|where|why|how)\b", re.I)


def orders_change(asked: str) -> bool:
    """In any part of it: "is the kitchen light on? If not, turn it on"."""
    parts = re.split(r"[.!?;,]\s+", (asked or "").replace("\u2019", "'"))
    return any((_ORDER.search(p) or _SHORT_ORDER.match(p)) and not _QUESTION.match(p) for p in parts)


_LOOKS = re.compile(r"(?:get|list|search|find|read|check|show)_|\w+_(?:status|state|now|history|summary)$", re.I)


def only_looks(name: str) -> bool:
    """A tool that reads and changes nothing: the house state, a list, a search for a tool."""
    from ..staff.policy import READS
    from .prune import SEARCH

    return name == SEARCH or bool(_LOOKS.match(name)) or (name in READS and name not in ("write_note", "append_to_file"))


def backs(name: str, asked: str = "") -> bool:
    """May a success of this tool stand behind "done"? A look doesn't when a change was asked for: the local model read
    the house state and said "The kitchen lights are now on." (Dec 22)."""
    return not (only_looks(name) and orders_change(asked))


def _result(call: dict[str, Any]) -> Any:
    try:
        return json.loads(str(call.get("result") or ""))
    except ValueError:
        return None


def waiting(call: dict[str, Any]) -> bool:
    """The tool only set the action up: nothing happens before the user's yes."""
    return bool(call.get("ok")) and '"pending_confirmation"' in str(call.get("result") or "")


def proves(call: Any, asked: str = "") -> bool:
    """It ran, it worked, and it did more than look when a change was asked for. A tool can answer without an error and
    still not have done it: held for a yes, refused, or "logged": false."""
    if not isinstance(call, dict) or not call.get("ok") or waiting(call) or not backs(str(call.get("name") or ""), asked):
        return False
    out = _result(call)
    return not (isinstance(out, dict) and (out.get("error") or out.get("status") in ("refused", "failed", "error")
                                           or any(out.get(k) is False for k in ("ok", "saved", "logged", "sent", "done"))))


def backed(tool_calls: Iterable[dict[str, Any]] | None, asked: str = "") -> bool:
    """A tool that succeeded this turn, and did more than look when the user asked for a change."""
    return any(proves(c, asked) for c in tool_calls or ())


# The four things that matter most when they are wrong. For each: the words that say it was done, the verb of a promise,
# and which tools can have done it (any other tool only counts when its own result says so).
_HOUSE_WIDE = r"mode|scene|routine|protocol|script|confirm|undo|hass|house"
_LOCK, _SWITCH, _SEND, _SAVE = "lock", "switch", "send", "save"
_KINDS: dict[str, tuple[re.Pattern[str], str, re.Pattern[str]]] = {
    _LOCK: (re.compile(r"\b(?:un)?lock(?:ed|ing)\b", re.I), r"(?:un)?lock",
            re.compile(rf"lock|door|garage|{_HOUSE_WIDE}", re.I)),
    _SWITCH: (re.compile(r"\b(?:turn|switch)(?:ed|ing) (?:\w+ ){0,4}(?:on|off)\b", re.I), r"turn|switch|shut",
              re.compile(r"^(?!set_lock$|set_garage$|set_timer$|set_reminder$|(?:add|log|write|save|remember)(?:_|$))", re.I)),
    _SEND: (re.compile(r"\b(?:sent|sending|texted|texting|emailed|emailing)\b", re.I), r"send|text|email",
            re.compile(r"send|text|sms|mail|messag|repl|phone|share|notify|inbox|confirm|undo", re.I)),
    _SAVE: (re.compile(r"\bsav(?:ed|ing)\b", re.I), r"save",
            re.compile(r"^(?!set_(?:light|switch|lock|garage|thermostat|house_mode)$)", re.I)),
}
_NOT_DONE = {_LOCK: "I didn't lock or unlock anything.", _SWITCH: "I didn't switch that.",
             _SEND: "I didn't send anything.", _SAVE: "I didn't save anything."}
# what an order wants to be true at the end, and the word that would say it is
_WANTS: tuple[tuple[re.Pattern[str], str, str], ...] = tuple((re.compile(rx, re.I), state, kind) for rx, state, kind in (
    (r"\block\b", "locked", _LOCK), (r"\bunlock\b", "unlocked", _LOCK),
    (r"\b(?:turn|switch|shut)\b.*\boff\b|\boff\W*$", "off", _SWITCH),
    (r"\b(?:turn|switch)\b.*\bon\b|\bon\W*$", "on", _SWITCH),
    (r"\b(?:send|text|e-?mail|message)\b", "sent", _SEND), (r"\bsave\b", "saved", _SAVE)))
_OPPOSITE = {"on": "off", "off": "on", "locked": "unlocked", "unlocked": "locked"}
_GO_AHEAD = re.compile(r"\W*(?:(?:yes|yeah|yep|yup|sure|ok|okay|please|do it|go ahead|go for it|confirm|confirmed|do that|now)\b\W*)+$",
                       re.I)
_CLAUSE = re.compile(r"(?<=[.!?])\s+|\s*[,;:\u2013\u2014\n]\s*|\s+-\s+|\s+(?:and|but|so|then)\s+", re.I)
_UNSURE = re.compile(r"\b(?:if|once|when|until|before|after|whether|should|would|could|can|may|might|to be|to get|which|no|"
                     r"needs?|waiting|ready)\b", re.I)
_NOT = re.compile(r"\b(?:\w+n't|not|cannot|unable|nothing|never|nobody|want me to)\b", re.I)
_BEFORE = re.compile(r"\b(?:already|still|currently)\b", re.I)
_LATER = re.compile(r"\b(?:remind|reminder|task|to-?do|timer|alarm|every|whenever|routine)\b", re.I)  # words to keep, not an order
_ASKS_BACK = re.compile(r"\b(?:which|what|who|whom|when|where|how|did you mean|do you mean)\b[^.!?]*\?", re.I)
_WAIT_FOR_YES = re.compile(r"\b(?:say|reply|answer|confirm|respond|type|tap)\b[^.!?]{0,30}\b(?:yes|confirm|ok(?:ay)?)\b", re.I)
_YOUR_YES = re.compile(r"\b(?:confirm|confirmation|your (?:yes|ok|okay|go-ahead|pin)|say yes|waiting)\b", re.I)
_NAMELESS = frozenset("light lights lamp door doors plug plugs the is are was were it its it's s re they that and all both of a an "
                      "now on off locked unlocked mode state status room house everything every everywhere already still "
                      "currently right yes ok okay your".split())


def go_ahead(said: str) -> bool:
    """A bare "yes, do it": what it orders was said before."""
    return bool(_GO_AHEAD.match(said or ""))


def wanted(asked: str) -> list[tuple[str, str]]:
    """The (state, kind) an order wants: "turn off the lamp and lock up" wants off and locked. [] for a question."""
    if go_ahead(asked):
        return [(state, kind) for _, state, kind in _WANTS if kind != _SWITCH]
    parts = [p for p in re.split(r"[.!?;,]\s+|\s+(?:and|then)\s+", (asked or "").replace("\u2019", "'"))
             if p and not _QUESTION.match(p) and not _LATER.search(p)]
    if not orders_change(asked):
        return []
    return [(state, kind) for rx, state, kind in _WANTS if any(rx.search(p) for p in parts)]


def _seen(clause: str, state: str, calls: list[dict[str, Any]]) -> bool | None:
    """Does something read this turn show it? True or False when it does, None when nothing read says either way."""
    words = set(re.findall(r"[a-z]+", clause.lower())) - _NAMELESS
    pairs = [(set(re.findall(r"[a-z]+", key.lower())) - _NAMELESS, value.lower()) for c in calls
             for key, value in re.findall(r'([A-Za-z][A-Za-z_ ]*)"?\s*(?::|=|\bis\b)\s*"?([A-Za-z]+)', str(c.get("result") or ""))]
    pairs = [(key, value) for key, value in pairs if value in (state, _OPPOSITE.get(state))]
    named = [value for key, value in pairs if key & words or not words]
    return all(value == state for value in named) if named else None


def unproven(text: str, tool_calls: Iterable[dict[str, Any]] | None, asked: str = "") -> list[str]:
    """The sentences of ``text`` that say (or promise) something was done that no result of this turn proves."""
    ran = [c for c in tool_calls or () if isinstance(c, dict) and c.get("ok")]
    did = [c for c in ran if proves(c, asked)]
    acted = [c for c in did if not only_looks(str(c.get("name") or ""))]
    pending = any(waiting(c) for c in ran)
    wants = [] if go_ahead(asked) and ran else wanted(asked)
    text = (text or "").replace("\u2019", "'").strip()
    asks_back = bool(_ASKS_BACK.search(text))
    out = []
    for sentence in re.split(r"(?<=[.!?])\s+|\n+", text):
        if not sentence or sentence.rstrip().endswith("?") or (pending and _YOUR_YES.search(sentence)):
            continue
        if (not did and claims_action(sentence)
                or wants and any(_false_clause(c, wants, ran, acted) for c in _CLAUSE.split(sentence) if c)
                or wants and not pending and not asks_back and _promises(sentence, wants, acted)):
            out.append(sentence)
    return out


def _can(kind: str, calls: list[dict[str, Any]]) -> bool:
    done, _, tools = _KINDS[kind]
    return any(tools.search(str(c.get("name") or "")) or done.search(str(c.get("result") or "")) for c in calls)


def _says(clause: str, state: str) -> bool:
    """"The door is locked", "now it's off", "Message sent." and not "it's on the list" or "to turn the oven off"."""
    word = state + r"\b(?!\s+(?:the|your|my|a|an|it|this|that|time|track|\w+day)\b)"
    return bool(re.search(rf"(?:\b(?:is|are|been|now)|'s|'re)\s+(?:now\s+|all\s+|back\s+)?{word}", clause, re.I)
                or re.match(rf"\W*(?:(?!(?:to|turn|switch|lock|unlock|send|save|was|were)\b)[\w']+\s+){{0,5}}{state}(?:\s+now)?\W*$",
                            clause, re.I))


def _false_clause(clause: str, wants: list[tuple[str, str]], ran: list[dict[str, Any]], acted: list[dict[str, Any]]) -> bool:
    if _NOT.search(clause) or _UNSURE.search(clause):
        return False
    for state, kind in wants:
        if _OPPOSITE.get(state) and not re.search(rf"\b{state[:-2] if kind == _LOCK else state}", clause, re.I):
            continue  # "the front door is unlocked" after "lock it" is no claim that it was done
        says, did = _says(clause, state), _KINDS[kind][0].search(clause)
        if not (says or did) or _can(kind, acted):
            continue
        seen = _seen(clause, state, ran)
        if _BEFORE.search(clause) and not re.search(r"\bnow\b", clause, re.I):
            if seen is False or not ran:  # "already locked", and nothing was read, or it reads the other way
                return True
        elif not (seen and (says or re.search(r"\bwas\b", clause, re.I))):
            return True
    return False


def _promises(sentence: str, wants: list[tuple[str, str]], acted: list[dict[str, Any]]) -> bool:
    """"I'll lock it for you", "say yes to go ahead": with nothing set up, no yes is waited for and nobody will do it."""
    if not acted and _WAIT_FOR_YES.search(sentence):
        return True
    verbs = "|".join(dict.fromkeys(_KINDS[kind][1] for _, kind in wants if not _can(kind, acted)))
    m = verbs and re.search(rf"\b(?:I'll|I will|I'm going to|let me)\s+(?:just\s+|now\s+|go ahead and\s+)*(?:{verbs})\b(.*)",
                            sentence, re.I)
    return bool(m) and not _UNSURE.search(m[1])


def unbacked(text: str, tool_calls: Iterable[dict[str, Any]] | None, asked: str = "") -> bool:
    """A claimed action with nothing behind it: never said out loud."""
    return bool(unproven(text, tool_calls, asked))


def correction(text: str, tool_calls: Iterable[dict[str, Any]] | None, asked: str = "", nothing: str = UNBACKED_REPLY) -> str:
    """What to say in place of ``text``, or ``text`` itself when every claim in it is proven. ``nothing``: the line for a
    turn that changed nothing at all."""
    calls = [c for c in tool_calls or () if isinstance(c, dict)]
    false = unproven(text, calls, asked)
    if not false:
        return text
    if any(waiting(c) for c in calls):
        return WAITING_REPLY
    if not any(proves(c, asked) and not only_looks(str(c.get("name") or "")) for c in calls):
        return nothing
    kinds = {kind for _, kind in wanted(asked) if any(_KINDS[kind][0].search(s) or re.search(
        rf"\b(?:{'|'.join(st for st, k in wanted(asked) if k == kind)})\b", s, re.I) for s in false)}
    kept = [s for s in re.split(r"(?<=[.!?])\s+|\n+", text.strip()) if s and s.replace("\u2019", "'") not in false]
    return " ".join([*kept, *(_NOT_DONE[k] for k in (_LOCK, _SWITCH, _SEND, _SAVE) if k in kinds)]) or nothing


def log_blocked(text: str, where: str) -> None:
    log.warning("voice: held back a claimed action no tool backed this turn (%s): %r", where, text[:200])
