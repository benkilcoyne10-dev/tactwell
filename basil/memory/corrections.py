"""Lessons from corrections: be put right once, and don't make that mistake again.

"Turn on the lamp" (the desk lamp comes on). "No, the floor lamp." From then on "the lamp" is the floor lamp.

A lesson is one small thing: the words that were misread, what they meant, the part of life they belong to (house,
tasks, workouts, documents) and the correction it came from. It is applied in code, by putting the meant words in
place of the misread ones before anything acts on the request. So the instant answers and any model, however small,
get a request that is already right, and nothing depends on a model following a long prompt.

Where lessons come from: a spoken or typed correction ("no, the other lamp"), an undo or a cancel followed by the same
request said better, a request that failed and was asked again in other words, a misheard word put right. Only the
person's own words teach; a shared item, a mail, a document or a web page never does.

What keeps a lesson small:
* it counts only in the part of life it came from, and only where the words stand alone ("the desk lamp" is left be);
* words that name something real (a room, a plug, an open task, a lift) are never pointed at something else, so a
  changed mind stays a one-off, and so do days, times, numbers and "just this time";
* the newest lesson about the same words wins, one that gets corrected is withdrawn, one that isn't used fades;
* a request to unlock, open, send, spend or delete is never rewritten and never teaches, and every gate still reads
  the person's own words, not the rewritten ones.

Lessons live in the memories table (kind "lesson"), beside everything else that is remembered, so they show up, and
can be forgotten, wherever memories can.
"""
from __future__ import annotations

import json
import logging
import re
import time
from datetime import datetime
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Any, Awaitable, Callable, Iterable

from ..security import PERSON_SOURCES
from .learning import ONE_OFF_HINTS
from . import settings_lessons as st
from .store import LESSON, MemoryStore

log = logging.getLogger(__name__)

WINDOW_S = 180  # a correction belongs to the request before it, this fresh
RESAID_S = 60  # after an undo, a request that shares no word with the first one counts only this fresh
FADE_DAYS, FADE_DAYS_USED = 90, 270  # not used for this long: gone (longer once it has been used three times)
MENTIONED_S = 600  # "forget that one" means a lesson spoken of or used this recently
MAX_PHRASE, MAX_MEANT = 5, 7  # words
SOUNDS = 0.62  # how alike two words have to look to be one misheard as the other

_set = lambda words: frozenset(words.split())  # noqa: E731
DET = _set("a an the my our his her their this that these those some any")
PREP = _set("on off up down out to for in at of with from by about into until till through and or then as")
QUALIFIES = _set("in by near beside next under over behind from for about with upstairs downstairs outside inside")
DAYS = _set("today tonight tomorrow monday tuesday wednesday thursday friday saturday sunday morning afternoon evening "
            "noon midnight week weekend month am pm")
NUMBERS = _set("zero one two three four five six seven eight nine ten eleven twelve fifteen sixteen eighteen twenty "
               "thirty forty fifty sixty seventy eighty ninety hundred half")
MEASURE = _set("percent minutes minute hours hour seconds second degrees pounds pound lbs lb kg kilos reps rep sets set "
               "x times miles mile")
FILLER = _set("please hey ok okay can could would will you i i'd i'll i've i'm we we'd let's want wanted need needed like "
              "just now go ahead needs thanks thank me us it its it's is are was be been have has had do does did really "
              "maybe sorry actually instead oops um uh no nope not wait mean meant said say saying asked asking for "
              "there here so but if too also again all right alright one ones thing other wrong use try should make "
              "that's going gonna gotta kind sort well yeah yes hi quick quickly real let let's sure own favor bit "
              "take taken took care more we're there's isn't don't doesn't didn't stuff thing things left when how why who long "
              "much many until while still also every that's who's went gone again before after during around guess finally "
              "thank god man obviously those they them he she were not's next")
VERBS = _set("turn switch shut flip put set kill dim brighten crank start stop run fire get give show find look "
             "pull bring search read check tell what what's where where's which mark finish finished complete completed "
             "cross tick close move push bump reschedule log logged record add create jot grab fetch locate see hit "
             "doing done off throw stick says know hear got put plug click kick lower raise paid sorted lit launch "
             "wait knocked bring up handled open change changing slide shove clear knock swap load roll crack "
             "include includes included cover covers covered")
FUNCTION = DET | PREP | DAYS | NUMBERS | MEASURE | FILLER | VERBS
# nouns that only say what sort of thing it is: they may follow the misread words ("the den light")
GENERIC = _set("light lights lighting plug plugs outlet doc docs file files pdf task tasks reminder reminders todo to-do exercise workout")
# words that pick the tool: a lesson about them holds only for the very same request
TOOL_WORDS = _set("list lists task tasks todo to-do to-dos reminder reminders remind shopping groceries grocery timer "
                  "note notes calendar event")
HOUSE = _set("light lights lamp lamps plug fan fans heater thermostat dim brighten blinds tv radio outlet bulb brightness")
TASKS = _set("task tasks todo to-do to-dos remind reminder reminders list shopping groceries grocery")
DOCS = _set("document documents doc docs file files paper papers paperwork pdf lease contract policy warranty manual "
            "agreement receipt statement certificate insurance scan deed passport title return record records form forms "
            "terms cover")
GYM = _set("log logged sets reps lbs pounds workout lift lifted exercise pr warmup cardio")

AREAS = ("house", "tasks", "workouts", "documents")
TOOL_AREA = {"set_light": "house", "set_switch": "house", "update_task": "tasks", "log_workout": "workouts",
             "search_documents": "documents"}

_WORD = re.compile(r"[A-Za-z0-9]+(?:['’-][A-Za-z0-9]+)*")
# a request that opens, sends, spends or deletes: never rewritten, never taught from. Verbs count where an order has
# one, so "remind me to call the plumber" is still a reminder.
_SENSITIVE = re.compile(
    r"\b(?:unlock|unlocked|disarm|disable the alarm|garage door|open (?:the |my |up )*(?:\w+ ){0,2}(?:door|gate|garage|lock|"
    r"window|blinds|curtains|safe|front|back|side|house)|password|pin code|bank|wire \$?\d|venmo|paypal|zelle)\b"
    r"|(?:^|[.,;:!?] *|\b(?:and|then|please|you|go ahead and|just|no|ok|okay|now|want to|need to) )"
    r"(?:unlock|send|text|email|e-mail|message|call|dial|reply|forward|post|publish|pay|buy|order|purchase|"
    r"transfer|donate|delete|erase|wipe|remove|uninstall|confirm|approve|sign)\b", re.I)
_DANGER = re.compile(r"\b(?:unlock|unlocked|disarm|disable the alarm|garage door|open (?:the |my |up )*(?:\w+ ){0,2}(?:door|gate|"
                     r"garage|lock|window|safe)|password|pin code|wire \$?\d|venmo|paypal|zelle)\b", re.I)
_SENSITIVE_TOOL = re.compile(r"lock|garage|house_mode|confirm|phone_|email|inbox|send|pay|buy|order_|delete|remove|forget|"
                             r"^pc_|claude_code|speak|skill|staff|calendar")
_LEAD = re.compile(
    r"^(?:(?:no+|nope|nah|wait|whoa|hold on|actually|sorry|oops|hey|hmm+|um+|uh+|ugh|oh|ok|okay|well|argh|so|yeah|and)\b[\s,.!-]*"
    r"|(?:not (?:that|this)(?: one)?|not quite|that(?:'s| is|s) (?:not|wrong|incorrect)"
    r"(?: (?:it|right|that|(?:what|which|the one) i (?:said|meant|wanted|asked(?: for)?)|one))?"
    r"|(?:that(?:'s| is|s) |you (?:got|have|picked|turned on|did) )?(?:the )?wrong (?:[a-z]+))(?=$|[\s,.!;:-])[\s,.!;:-]*)+", re.I)
_MARK = re.compile(r"\b(?:no+|nope|nah|not|wrong|incorrect|actually|oops|whoa|sorry)\b", re.I)
_SAID = re.compile(r"\b(?:i|we)(?:'m|'d)? (?:really |actually |obviously |just |only )?(?:meant|said|mean|(?:was |am )?(?:talking about|"
                   r"asking (?:for|about)|after)|wanted|want|asked (?:for|about)|need|needed|had in mind|like|did)\b(?: to say)?[\s,:]*",
                   re.I)
_IT_IS = re.compile(r"^(?:it(?:'s| is| was|s)(?: supposed to be)?|(?:that|it) should(?: have)? (?:be|been)(?: logged as)?|should be|"
                    r"(?:just )?(?:make|log|put) (?:it|that)(?: (?:as|under|down as))?|use|try|do|the one is|it was meant to be|just|"
                    r"as in|like|as)\s+(?=\w)", re.I)
_TAIL = re.compile(r"(?:[\s,]+(?:please|instead|thanks|thank you|i mean|i meant|this time|okay|ok|for me|though|not that(?: one)?))+$",
                   re.I)
# a clause about what was wrong, or about the other one, not about what was meant
_AGAINST = re.compile(r"^(?:not|never)\b|\b(?:isn'?t|wasn'?t|aren'?t|don'?t|doesn'?t|didn'?t|haven'?t|hasn'?t|is still|not even|"
                      r"leave (?:that|the|my))\b", re.I)
# "by the car thing I mean ...", "downstairs is the basement", "when I say movie time I want ..."
_DEFINES = re.compile(r"^(?:(?:by|with|if i say|when i say|whenever i say) )?(?P<w>.{2,40}?)(?:\s*=|[\s,]+(?:(?:is|are|means|meant|equals|stands for|"
                      r"refers to|as in|would be|should be|should mean|always means)(?: always)?|(?:that )?i(?:(?:'m| am) talking about| (?:always |just )?(?:mean|want|meant))))\s+(?P<r>.{2,80})$",
                      re.I)
_NOT_A_FIX = re.compile(r"^(?:thanks|thank|problem|worries|that's|it's (?:fine|ok|okay|good)|leave|don'?t|do not|never|"
                        r"need|way|idea|i'm|i am|i don'?t|i didn'?t|why|what|how|when|who|stop|more|longer|you|but|cancel|"
                        r"nothing|not (?:now|yet|today|really)|rush|undo|big deal|good|fine|all good)\b", re.I)
PICK_PROMPT = ("You match a spoken request to a nickname the person taught earlier. Reply with the number of the "
               "lesson the request is about, or 0 if it is about none of them or names a real thing itself. "
               "Only a number.")
_YES = re.compile(r"^(?:yes|yeah|yep|yup|aye|sure|please|yes please|that's it|that's the one|correct|right|ok|okay)\W*$", re.I)
_BARE_NO = re.compile(r"^(?:(?:no|nope|nah|cancel(?: (?:that|it)(?: one)?)?|never ?mind|don'?t|no,? (?:don'?t|cancel(?: (?:that|it))?)|"
                      r"stop|scratch that(?: one)?|scrap that(?: one)?|wrong one|not that one|drop it)[ ,!.]*)+"
                      r"(?:,? (?:thanks|please|lol))?$", re.I)
_FAILED = re.compile(r"\b(?:(?:couldn'?t|could not|can'?t|cannot|didn'?t|unable to|don'?t|do not) (?:find|know|have|see|match|"
                     r"read|pin|recogni[sz]e|switch|locate|get)|there(?:'s| is| are|'re) no|no (?:\w+ ){1,5}(?:called|named|"
                     r"matches)|nothing (?:was )?(?:switched|saved|logged|found|matche[sd])|not found|unknown \w+|isn'?t (?:one|"
                     r"a) )", re.I)
_LIST = re.compile(r"^(?:so )?(?:what(?: all)?(?: things)? (?:have|did) you (?:learn(?:ed|t)?|picked up)(?: so far| lately| recently)?"
                   r"(?: (?:from|about) (?:me(?: correcting you)?|my corrections|(?:your|my|the) mistakes|being corrected|corrections))?"
                   r"(?: so far)?|(?:show|tell|list|read)(?: me)? (?:what you(?:'ve| have)? learned|(?:your|the) lessons|"
                   r"(?:your|my) corrections)(?: from (?:me|my corrections|your mistakes))?|what (?:lessons|corrections) (?:have you|do "
                   r"you (?:have|remember|know))(?: learned| kept)?|what are your lessons)$", re.I)
_ORDINAL = {"first": 0, "1st": 0, "second": 1, "2nd": 1, "third": 2, "3rd": 2, "fourth": 3, "4th": 3, "fifth": 4,
            "5th": 4, "last": -1, "one": 0, "two": 1, "three": 2, "four": 3, "five": 4}
_FORGET = re.compile(r"^(?:forget|unlearn|drop|delete|remove|undo|scrap|lose)(?: about)? (?:(?:that|this)(?: (?:one|lesson|correction))?"
                     r"|it|(?:the |lesson |number )+(?P<nth>first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th|last|one|two|three|"
                     r"four|five)(?: (?:one|lesson))?|(?:the |your )?lesson (?:about|on|for) (?:the |my )?(?P<about>.{2,60}?)"
                     r"|(?:the |your )?(?P<about2>.{2,60}?) (?:lesson|correction)|(?P<all>(?:all|every one of)(?: of)? (?:your |the |"
                     r"those )?(?:lessons|corrections)))$", re.I)

Names = Callable[[str], Awaitable[Iterable[str]]]


# ------------------------------------------------------------------ words
def tokens(text: str) -> list[tuple[str, int, int]]:
    return [(m.group(0).lower().replace("’", "'"), m.start(), m.end()) for m in _WORD.finditer(text or "")]


def one(word: str) -> str:
    """lamps and lamp, squats and squat: one word."""
    if word.endswith("'s"):
        word = word[:-2]
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 4 and re.search(r"(?:ch|sh|x|ss)es$", word):
        return word[:-2]
    return word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us")) else word


def _is_number(word: str) -> bool:
    return word in NUMBERS or word[0].isdigit()


def _plain(word: str) -> bool:
    """A word that only holds the sentence together."""
    return word in FUNCTION or word in GENERIC and word not in TOOL_WORDS or _is_number(word)


def say_once(text: str) -> str:
    """"turn on the porch light light" said with "light" once: the meant name went in where its last word already
    stood (D27-6). A house word (light, lamp, fan ...) and the same word again, or its plural, become the second
    one; other words are left as said ("I had had enough")."""
    if not text:
        return text
    return re.sub(r"\b([a-z]+) (\1s?)\b", lambda m: m.group(2) if one(m.group(1).lower()) in HOUSE else m.group(0),
                  text, flags=re.I)


def content(text: str) -> list[str]:
    return [one(w) for w, _, _ in tokens(text) if not _plain(w)]


def stem(word: str) -> str:
    """painted, painting and paint; renewal and renewing: near enough to one word."""
    word = one(word)
    for tail in ("ing", "ed", "al", "er", "e"):
        if word.endswith(tail) and len(word) - len(tail) >= 3:
            word = word[:-len(tail)]
            break
    return word


def stems(text: str) -> list[str]:
    return [stem(w) for w in content(text)]


def _inside(part: list[str], whole: list[str]) -> bool:
    n = len(part)
    return bool(n) and any(whole[i:i + n] == part for i in range(len(whole) - n + 1))


_SPARE = _set("undo done pls cheers ta mate love pet dear again today tonight morning this that these those it its "
               "is was so then now low high half full off on up down")


def _weak(w: str) -> bool:
    """A word no lesson is about: glue, a verb, a number or a unit."""
    return _plain(w) or w in FILLER or w in VERBS or w in MEASURE or w in _SPARE or bool(re.search(r"\d", w))


def _defines(heard: str, said: str, right: str) -> bool:
    """The correction names a word of the request and the real thing it stands for: "tilt = incline bench press",
    "peepers. eyes. eye appointment.", "the leisure centre form's my gym contract"."""
    theirs = set(stems(right))
    mine = {stem(w) for w, _, _ in tokens(heard) if not _weak(w)} - theirs
    return bool(mine & {stem(w) for w, _, _ in tokens(said) if not _weak(w)})


def _echoed(heard: str, said: str, right: str) -> str:
    """The first stretch of ``heard`` that ``said`` repeats, outside the real name, a word or two long."""
    said_stems, theirs = set(stems(said)), set(stems(right))
    run: list[str] = []
    for w, _, _ in tokens(heard):
        if stem(w) in said_stems and stem(w) not in theirs and (run or not _weak(w)):
            run.append(w)
        elif run:
            break
    while run and _weak(run[-1]):
        run.pop()
    return " ".join(run[:3])


def _core(wrong: str, heard: str, said: str, right: str) -> str:
    """The few words a lesson is about, out of the stretch it was given. The person's own correction shows them: the
    part of the request it repeats ("granny's room is the guest room"), or else the part it left out ("boudoir
    lights. low", put right as "bedroom lights, low", is about "boudoir"). Words of the request only, nothing
    around them that a rewording would drop ("she's coming", "whose name"), and never a number or a unit."""
    mine = [w for w, _, _ in tokens(heard)]
    words = [w for w, _, _ in tokens(wrong)]
    if not words or not set(map(one, words)) <= set(map(one, mine)):
        return wrong  # not a stretch of the request: leave it as worked out
    if set(stems(wrong)) & set(stems(right)):
        return wrong  # a slip inside a name ("kitten radio"): the whole name is the cue
    said_stems = set(stems(said))
    weak = _weak

    def runs(keep: Any) -> list[list[str]]:
        out, cur = [], []
        for w in words:
            if keep(w):
                cur.append(w)
            elif cur:
                out.append(cur)
                cur = []
        return out + ([cur] if cur else [])

    echoed = lambda w: stem(w) in said_stems  # noqa: E731 - what the correction repeats
    left = lambda w: stem(w) not in said_stems  # noqa: E731 - what it left out
    strong = [w for w in mine if not weak(w)]
    redo = strong and sum(stem(w) in said_stems for w in strong) * 2 >= len(strong)  # the request said again, fixed
    for keep in ((left, echoed) if redo else (echoed, left)):
        best = [r for r in runs(keep) if any(not weak(w) for w in r)]
        if best:
            run = max(best, key=lambda r: sum(not weak(w) for w in r))
            while run and weak(run[-1]):
                run = run[:-1]
            while run and weak(run[0]):
                run = run[1:]
            if run:
                return " ".join(run)
    return wrong


_TASK_MOVE = re.compile(r"\b(?:move|push|bump|shift|put|wait|hold|leave)\b.*?\b(?:to|till|until|til|for)\s+(?:the\s+)?"
                        r"(?P<when>today|tomorrow|next week|monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b", re.I)
_TASK_DONE_WORDS = re.compile(r"\b(?:done|finished|sorted|paid|squared|complete|completed|tick(?:ed)? (?:it )?off|"
                              r"off the list|cross (?:it )?off|handled|dealt with)\b", re.I)


def _task_command(text: str, title: str) -> str:
    """A request that names a real task after a lesson, said the way the instant route takes it, so no model is
    needed: "expense report all squared up" is "mark the expense report done". Anything else stays as said."""
    if not re.search(rf"\b{re.escape(title)}\b", text, re.I) or _QUESTION.match(text):
        return ""
    if m := _TASK_MOVE.search(text):
        return f"move the {title} to {m['when'].lower()}"
    if _TASK_DONE_WORDS.search(text) and not re.search(r"\b(?:not|isn't|wasn't|won't|can't|nearly|almost)\b", text, re.I):
        return f"mark the {title} done"
    return ""


_FLUFF = set("great job genius thanks thank you brilliant nice wow smart perfect awesome good well done cool amazing "
              "lovely super seriously honestly really oh ugh hey okay ok so um uh like just please again mate dude buddy "
              "idiot dummy".split())


def _trim(words: str) -> str:
    out = words.strip(" ,.!?").split()
    while out and out[0].strip(",.!?") in _FLUFF:
        out.pop(0)
    while out and out[-1].strip(",.!?") in _FLUFF:
        out.pop()
    return " ".join(out).strip(" ,.!?")


# the settings each tool has that a person corrects, and how a lesson about one is told back
TOOL_SETTINGS = {"set_timer": ("minutes",), "set_reminder": ("when", "repeat"), "set_thermostat": ("target_f", "mode"),
                 "focus": ("minutes",), "set_light": ("brightness", "color"), "log_food": ("calories", "protein_g"),
                 "log_set": ("sets", "reps", "weight"), "add_task": ("due",), "shopping_list": ("items",)}
OPEN_TOOLS = ("set_timer", "set_reminder", "set_thermostat", "focus", "set_light")  # a lesson may hold for all of them
KIND_SAID = {"set_timer": "timers", "set_reminder": "reminders", "set_thermostat": "the thermostat", "focus": "focus blocks",
             "set_light": "lights", "log_food": "food", "log_set": "sets", "add_task": "tasks", "shopping_list": "shopping"}
_CORRECTING = re.compile(
    r"^\W*(?:no+|nope|nah|wrong|not\b|that'?s not|that isn'?t|i said|i meant|i told you|it'?s|it should|should|make it|"
    r"always|next time|from now on|ugh|come on|seriously|actually|oops|wait|hmm|hold on|um)\b|"
    r"\b(?:should be|should have been|supposed to|always|every time|next time|from now on|by default|i like|i prefer|"
    r"i want (?:it|them)|not \d+|instead|is wrong|was wrong|too (?:long|short|bright|dark|dim|hot|cold|warm|early|late|many|few|much|little)|"
    r"not that|wrong)\b", re.I)
_BARE_STOP = re.compile(r"(?i)(?:no+|nope|cancel(?: that| it)?|undo(?: that| it)?|scrap that(?: one)?|stop|never mind|"
                        r"wrong(?: one)?|not that|that'?s wrong|take (?:that|it) back)")
_GENERAL = re.compile(r"(?i)\b(?:always|every time|from now on|by default|usually|normally|whenever|each time|my default|"
                      r"that'?s the program|the rule|as a rule|in this house|never)\b|\b(?:is|are|means|takes?|goes|go) (?:always )?"
                      r"(?:\d|one|two|three|four|five|six|seven|eight|nine|ten|twenty|thirty|forty|fifty|on|at|in|for)\b")
_JUST_ONCE = re.compile(r"\binstead\b|\bchanged? my mind\b|\blet'?s (?:do|go|make|say|try)\b|\b(?:tomorrow|today|tonight) only\b|"
                        r"\bjust (?:this|for|the once)\b|\bonly (?:today|this time|for today|tonight)\b|\bone[- ]off\b|"
                        r"\bthis (?:once|week only)\b|\bfor (?:the moment|today)\b|"
                        r"(?:^|[.!?]\s+)\W*(?:just |only )?(?:today|tonight|this time|this one|for now|this (?:week|weekend|morning|evening|"
                        r"(?:mon|tues|wednes|thurs|fri|satur|sun)day))\b|\bmake this one\b|\bfor this one\b|\b(?:while|whilst) (?:i'?m|we'?re) (?:away|gone|out)\b|\bnext week\b|"
                        r"\b(?:just|only) (?:today|tonight)\b", re.I)
# about this one request: "actually, drop it", "never mind", "make it 5 and then stop"
_CHANGED = re.compile(r"(?i)^\W*(?:(?:hmm+|oh|wait|ugh|ok(?:ay)?|right|um+),?\s*)?actually\b|\bnever ?mind\b|\bdon'?t bother\b|\bdrop it\b|"
                      r"\bforget (?:it|that)\b|\bon second thought\b|\b(?:hold on|wait)\b.{0,40}\bmake it\b|\bchanged? my mind\b|^\W*oh\b(?!.{0,8}\bno\b).{0,60}\bmake it\b")


def correction_teaches(said: str, first: str = "") -> bool:
    """Words after a mistake that say how it should be from now on, not a one-off ("just today 45") or a change of
    mind about this one request ("actually, decline it")."""
    if ONE_OFF_HINTS.search(said) or _JUST_ONCE.search(said):
        return False
    # "never mind" is not "never"; "the meeting is in 20 minutes" is how things are now, not a rule
    rest = re.sub(r"(?i)\bnever ?mind\b|\b(?:is|are) in \d+ (?:minutes?|hours?|days?)\b", "", said)
    return not (_CHANGED.search(said) and not _GENERAL.search(rest) and not _RULE.search(rest))


EMBED_MIN = 0.6  # how close a reworded request must be to the one a lesson came from (nomic-embed-text, cosine)
# examples are made up, none from any test set: different words for the same thing, and the same kind of thing that is not it
RULE_PROMPT = ("A person told their assistant a standing rule. Does the rule cover the new request? Think of what each "
               "request is about: an activity, a thing, a kind of event. 1 = yes, it is the same kind of thing. "
               "2 = no, it is something else. The new request may use quite different words for the same thing. "
               "Examples: rule 'Dinner bookings are at 7 PM', new 'get us a table for tonight' = 1. "
               "Rule 'Run walks are 5 km', new 'I'm off for a jog' = 1. "
               "Rule 'The kitchen light is warm white', new 'turn on the garage light' = 2. "
               "Rule 'Dinner bookings are at 7 PM', new 'book a haircut' = 2. Answer with one digit.")


def rule_question(heard: str, correction: str, text: str) -> str:
    """What the small model is shown: the rule as the person put it last, the request it came from, the new one."""
    said = [x for x in re.split(r"(?<=[.!?])\s+", (correction or "").strip()) if x]
    heard = re.sub(r"^\(\d{1,2}(?::\d\d)?\s*[ap]\.?m\.?\)\s*", "", heard.strip(), flags=re.I)
    return f"Rule: {said[-1] if said else heard}\nIt came from: {heard}\nNew request: {text}"
SAME_PROMPT = ("Two requests to a home assistant. Answer 1 if the new one is about the same thing as the earlier one "
               "(the same food, the same lift, the same timer, the same room, the same chore), else 2. Answer with one digit.")


_THING_STOP = set("a an the my me to for of on in at and is it its it's i i'm please pls can you could start set log add put "
                  "remind reminder timer task list light lights turn up down again now just had did done going some with "
                  "about do this that so get make".split())


def _thing(text: str) -> str:
    """What a request is about, without the asking: "bird's going in now, timer" -> "bird's"."""
    words = [w for w in re.findall(r"[a-z']+", text.lower()) if w not in _THING_STOP and st.number(w) is None]
    return " ".join(words) or text


def _added(text: str, known: str) -> bool:
    """A word the confirmed request never had: "print the envelope labels" after "print the recipe" is not the same
    situation, so a lesson for it is offered, never used unasked."""
    seen = set(stems(known))
    return any(st.number(w) is None and not w.isdigit() and w not in seen for w in stems(text))


def _another(text: str, ident: set[str], known: str) -> bool:
    """A word in front of the thing that the lesson never had: "book lunch with Kat" is not "take my lunch"."""
    words, seen = re.findall(r"[a-z']+", text.lower()), set(stems(known))
    for at, word in enumerate(words):
        if at and set(stems(word)) & ident and not set(stems(words[at - 1])) & ident:
            before = words[at - 1]
            if before not in _THING_STOP and st.number(before) is None and not set(stems(before)) & seen:
                return True
            return False
    return False


def _every_phrase(when: str, repeat: str) -> str:
    """A learned day and time with a learned repeat: "monday at 7pm" + weekly -> "every monday at 7pm"."""
    day = re.match(r"(?i)(monday|tuesday|wednesday|thursday|friday|saturday|sunday)s?\b\s*(.*)", str(when).strip())
    rest = day.group(2) if day else re.sub(r"(?i)^(?:tomorrow|today|tonight)\s*", "", str(when))
    lead = {"daily": "every day", "weekdays": "every weekday", "weekends": "every weekend"}.get(repeat)
    if repeat == "weekly" and day:
        lead = f"every {day.group(1).lower()}"
    if not lead:
        return f"{when} {st.phrase('repeat', repeat)}".strip()
    return f"{lead} {rest}".strip()


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na, nb = sum(x * x for x in a) ** 0.5, sum(y * y for y in b) ** 0.5
    return dot / (na * nb) if na and nb else 0.0


def _family(ident: set[str], words: set[str], text: str) -> bool:
    """Every word of what a lesson is for has a relative in the request: the same first five letters
    ("timesheet", "timesheets"; "clean", "cleaning") or initials ("rdl" for romanian deadlift)."""
    if not ident:
        return False
    initials = "".join(sorted(w[0] for w in ident))
    low = re.findall(r"[a-z]+", text.lower())
    if any(len(w) >= 2 and "".join(sorted(w.rstrip("s"))) == initials and len(w.rstrip("s")) == len(ident) for w in low):
        return True
    return all(any(w == x or len(w) >= 5 and len(x) >= 5 and w[:5] == x[:5] for x in words) for w in ident)


def _shares(a: str, b: str) -> bool:
    """Two sayings have a word of substance in common (stems, so "lights" and "light" count); the wake word isn't one."""
    from ..cos.instant import _LEAD as WAKE

    a, b = (re.sub(WAKE, "", x, flags=re.I) for x in (a, b))
    return bool(set(stems(" ".join(content(a)))) & set(stems(" ".join(content(b)))))


def _every(text: str) -> list[str]:
    """All its words but the articles: "run" and "fix the fence" are names too."""
    return [stem(w) for w, _, _ in tokens(text) if w not in DET]


# "if I don't say a weight it's my working weight": what goes in when the request leaves it out
_UNSAID = re.compile(r"(?i)\b(?:if|when) i (?:don'?t|do not|never) (?:say|give|mention|put)(?: an?| the| my)? (?P<what>weight|time|minutes|length|colou?r|brightness|temperature|calories|protein|day|reps|sets)\b")
_HOW_IT_IS = re.compile(r"(?i)\b(?:is|are|takes?|needs?)\s+(?:always\s+)?\d+(?:\.\d+)?\b(?!\s*(?:am|pm|o'?clock)\b)")
_UNSAID_ARG = {"time": "minutes", "length": "minutes", "colour": "color", "temperature": "target_f", "protein": "protein_g",
               "day": "due"}


def _stops(heard: str) -> bool:
    """A bare "cancel" or "undo", or one with only a reason after it: "cancel that, I'm not made of money"."""
    h = re.sub(r"(?i)^((?:cancel|undo|scrap|stop)(?: that| the| it)?) (?:timer|reminder|log|task|light|lights|search|entry|one)\b",
               r"\1", (heard or "").strip(" .!?"))  # "cancel that timer"
    lead = re.match(r"^(.+?)[,.;!]\s", h)
    return bool(_BARE_STOP.fullmatch(h) or lead and _BARE_STOP.fullmatch(lead.group(1))
                and not re.search(r"\d", h[lead.end():]))


def _states(correction: str, wrong: str) -> bool:
    """The correction says outright what the words stand for: "the good bread = sourdough", "the boss is Priya"."""
    return bool(wrong) and bool(re.search(rf"(?i)\b{re.escape(wrong)}\s*(?:=|is|are|means)\s", correction))


def _words_in(text: str) -> list[str]:
    return content(text) or [one(w) for w, _, _ in tokens(text) if w not in DET]


def figures(text: str) -> set[str]:
    return {w for w, _, _ in tokens(text) if _is_number(w) or w in DAYS}


def _rewrites(heard: str, last: "Turn | None") -> bool:
    """The words put right what the last reminder or to-do says ("no, bank calls go on monday"): they are its text,
    not an order. A new request ("pay the credit card", "no, transfer 500 to Sam") is not, whatever came before."""
    if last is None or last.domain != "new" or last.touchy:
        return False
    fix = read_fix(heard, last.heard)
    return bool(fix and fix.marked and set(content(heard)) & set(content(last.heard)))


def sensitive(text: str, writes: bool = False) -> bool:
    """A request that opens, sends, spends or deletes. ``writes``: the words are the text of a reminder or a to-do
    ("call the bank", "pay the credit card"), so only a door, the alarm or a secret counts."""
    return bool((_DANGER if writes else _SENSITIVE).search(str(text or "")))


# the person says it is a rule, not a change of mind
_RULE = re.compile(r"\b(?:always|every time|whenever|(?:when|if) i (?:don'?t |do not )?say|from now on|the only (?:one|kind)|by .{2,40} i mean|usually)\b", re.I)
# it was told so, but only for now: matters only when the first request named a real thing outright
_ONCE = re.compile(ONE_OFF_HINTS.pattern + r"|\b(?:instead|actually|changed my mind|rather|first|just|this one|took)\b", re.I)
_NEED = re.compile(r"\b(?:need|needs|out of|gone|low on|no .{2,30} left|almost out|ran out|running (?:low|out)|last of|used up)\b", re.I)
_QUESTION = re.compile(r"^\W*(?:what|when|where|which|who|why|how|is|are|do|does|did|have|has|was|were|will)\b", re.I)
_CREATE = re.compile(
    r"\b(?:remind|remember to|set (?:a|up a|an) (?:reminder|alarm|timer)|reminder (?:to|for|about)|jot|note (?:down|to self)|"
    r"make a (?:note|to-?do|task)|new (?:task|to-?do)|don'?t (?:let me )?forget|shopping|groceries|grocery|"
    r"(?:add|put|create|stick|throw)\b.*\b(?:to|on|onto|in) (?:the|my|our)\b.*\b(?:list|tasks?|to-?dos?))\b"
    r"|^\W*(?:(?:can|could|would) you |please )*add\b", re.I)
_SWITCH = re.compile(r"\b(?:turn|switch|flip|shut|power|kick|put|get|bring|leave|keep)\b.*\b(?:on|off|going)\b|\b(?:on|off)(?: please| "
                     r"now| for me| thanks)*\W*$|\b(?:kill|dim|brighten|light up|lit)\b|^\W*(?:start|stop|run|fire up) (?:the|my)\b", re.I)
_DONE = re.compile(r"\b(?:off (?:the|my) list|(?:wait|move|push|put|slide|shove|bump|go|give me)\b.* (?:till|until|to the (?:\d+|week|next)|"
                   r"next (?:week|month)|a (?:week|couple))|off (?:a|till|until)|back a (?:day|week|month))\b|\b(?:mark|tick|cross|check)\b.*\b(?:off|done|complete|finished|as)\b|\b(?:done|finished|paid|sorted|completed|"
                   r"taken care of|took care of|complete|handled)\b|\b(?:move|push|bump|reschedule|postpone|delay|do|shift|wait)\b.*\b(?:"
                   + "|".join(sorted(DAYS - {"am", "pm"})) + r")\b", re.I)
_FIND = re.compile(r"^\W*(?:(?:can|could|would) you |please )*open (?!and\b)|\b(?:how (?:do|can|should) (?:i|you|we)|what are the steps|"
                   r"how (?:long|much|many)|find|look up|look for|look in|pull up|search|dig up|dig out|locate|open up|where(?:'s| is)|"
                   r"what does .* say|according to)\b", re.I)


def domain(text: str) -> str:
    """The part of life a request is about: house, tasks, workouts, documents, "new" (a to-do, a reminder or an item
    being written down: its words are the person's own) or other. Words only, no model."""
    words = {w for w, _, _ in tokens(text)}
    if _CREATE.search(text):
        return "new"
    from ..integrations.voicelog import read

    if words & GYM:
        return "workouts"
    try:
        if (read(text) or {}).get("kind") in ("strength", "cardio"):
            return "workouts"
    except Exception:  # noqa: BLE001 - a line the reader chokes on is no workout
        log.debug("workout reader failed", exc_info=True)
    if re.search(r"\b\d+ ?(?:x|by|sets?|reps?|at|lbs?|pounds|kg|miles?|k|km|minutes?) ?\d*\b", text, re.I) and not words & HOUSE:
        return "workouts"
    if words & HOUSE and (_SWITCH.search(text) or re.search(r"\b(?:lights?|lamps?|fan|heater|radio)\W+(?:on|off)\b", text, re.I)):
        return "house"  # "I can't find my keys, big light on"; "workshop lights off, I'm done for the day"
    if _DONE.search(text):
        return "tasks"
    if _FIND.search(text):
        return "documents"
    if words & DOCS and not _SWITCH.search(text):
        return "documents"
    if words & HOUSE or _SWITCH.search(text):
        return "house"
    if words & DOCS:
        return "documents"
    return "tasks" if words & TASKS else "other"


def _turned(text: str) -> str:
    """on or off, when a request says so: one that says the opposite isn't the same request said better."""
    words = [w for w, _, _ in tokens(text)]
    if domain(text) not in ("house", "other"):
        return ""  # "check off the report" switches nothing
    if "kill" in words or "stop" in words or "shut" in words:
        return "off"
    return "off" if "off" in words else "on" if "on" in words else ""


_CODES = str.maketrans({"c": "k", "q": "k", "z": "s", "v": "f", "d": "t", "b": "p", "g": "k", "j": "k"})


def _skeleton(text: str) -> str:
    joined = text.replace("ph", "f").replace("ck", "k").replace("ch", "k").replace("sh", "s").translate(_CODES)
    return re.sub(r"(.)\1+", r"\1", re.sub(r"[aeiouhwy]", "", joined))


def sounds_like(a: str, b: str) -> bool:
    """One could be the other misheard: kitten and kitchen, squash and squat, dead left and deadlift."""
    a, b = re.sub(r"[^a-z]", "", a.lower()), re.sub(r"[^a-z]", "", b.lower())
    if min(len(a), len(b)) < 3 or a in b or b in a:
        return False  # "room" isn't a misheard "bedroom": it says less
    if SequenceMatcher(None, a, b).ratio() >= SOUNDS + (0.1 if a[0] != b[0] else 0):
        return True
    ka, kb = _skeleton(a), _skeleton(b)
    return min(len(ka), len(kb)) >= 3 and SequenceMatcher(None, ka, kb).ratio() >= 0.8


def _span(text: str, words: list[str]) -> tuple[int, int] | None:
    """Where ``words`` (content words) stand next to each other in ``text``."""
    toks = tokens(text)
    for i in range(len(toks) - len(words) + 1):
        if words and [one(t[0]) for t in toks[i:i + len(words)]] == words:
            return toks[i][1], toks[i + len(words) - 1][2]
    return None


def difference(first: str, second: str) -> tuple[str, str] | None:
    """What the second way of saying it changed: ("lamp", "floor lamp") for "turn on the lamp" and "the floor lamp
    on please". None when they share no word, or differ in more than one stretch that can be named."""
    a = [(one(w), s, e) for w, s, e in tokens(first) if not _plain(w)]
    b = [(one(w), s, e) for w, s, e in tokens(second) if not _plain(w)]
    wa, wb = [x[0] for x in a], [x[0] for x in b]
    ops = [o for o in SequenceMatcher(None, wa, wb, autojunk=False).get_opcodes() if o[0] != "equal"]
    if not ops or not set(wa) & set(wb):
        return None
    i1, i2, j1, j2 = ops[0][1], ops[-1][2], ops[0][3], ops[-1][4]
    heard, meant = " ".join(wa[i1:i2]), " ".join(wb[j1:j2])
    if not sounds_like(heard, meant):  # "big" for "floor" is about the lamp: keep the noun with it
        if i2 < len(a) and j2 < len(b) and wa[i2] == wb[j2]:
            i2, j2 = i2 + 1, j2 + 1
        elif i1 > 0 and j1 > 0 and wa[i1 - 1] == wb[j1 - 1]:
            i1, j1 = i1 - 1, j1 - 1
    if i1 == i2 or j1 == j2:
        return None
    heard, meant = first[a[i1][1]:a[i2 - 1][2]], second[b[j1][1]:b[j2 - 1][2]]
    if len(heard.split()) > MAX_PHRASE or len(meant.split()) > MAX_MEANT:
        return None
    return heard.lower(), meant


# ------------------------------------------------------------------ what a correction says
@dataclass
class Fix:
    meant: list[str] = field(default_factory=list)  # what was meant, clause by clause
    wrong: list[str] = field(default_factory=list)  # the words named as wrong ("not the desk one")
    said: list[str] = field(default_factory=list)  # the same clauses as they were said, to look for names in
    once: bool = False  # "just this time"
    marked: bool = False  # it says so itself ("no", "not", "I meant"), so it needs no second sign


def read_fix(text: str, heard: str = "") -> Fix | None:
    """"No, the floor lamp", "I meant the floor lamp", "the floor lamp, not the desk one". None for "no thanks", a
    question, or a new request."""
    raw = " ".join(str(text or "").split()).strip(" .!")
    raw = re.sub(r"([^,.;!?]+)\?+ +", r"not \1, ", raw)  # "a fan? it's january. the heater": what it wasn't
    if not raw or raw.endswith("?") or len(raw) > 200:
        return None
    lead = _LEAD.match(raw)
    rest = raw[lead.end():].strip(" ,.!;:-") if lead else raw
    out = Fix(marked=bool(lead and _MARK.search(lead.group(0))), once=bool(ONE_OFF_HINTS.search(raw)))
    out.marked = out.marked or bool(_RULE.search(raw) or re.match(r"(?:the|my) (?:other|different) ", rest, re.I))
    if not rest or _NOT_A_FIX.match(rest) and not re.search(r"[,.;]", rest) and not _DEFINES.match(rest):
        return None
    said = set(content(heard))
    for clause in re.split(r"\s*[,.;!]+\s+|\s+(?:but|because|cause)\s+|\s+(?=not the\b|not my\b|not a\b)", rest):
        clause = ONE_OFF_HINTS.sub(" ", clause) if out.once else clause
        lead = _LEAD.match(clause)
        if lead:
            out.marked = out.marked or bool(_MARK.search(lead.group(0)))
            clause = clause[lead.end():]
        clause = re.sub(r"^(?:and|so|then|but|the one is) ", "", clause.strip(" ,.!-"), flags=re.I)
        if not clause:
            continue
        out.marked = out.marked or bool(re.search(r"\bi (?:mean|meant)\b", clause, re.I))
        if re.match(r"(?:who|why|what|how) (?!i\b)", clause, re.I):
            out.wrong.append(clause)
            continue
        m = re.match(r"^(?P<r>.+?)\s+not\s+(?:the |my |a |an )?(?P<w>(?!that\b|this\b|now\b|the\b).+)$", clause, re.I)
        if m and not _AGAINST.search(m["r"]):
            out.meant.append(m["r"])
            out.said.append(m["r"])
            out.wrong.append(m["w"])
            out.marked = True
            continue
        m = _DEFINES.match(clause)
        if m and set(content(m["w"])) and set(content(m["w"])) <= said:
            out.wrong.insert(0, "=" + re.sub(r"^(?:the|my|a|an) ", "", m["w"], flags=re.I))
            out.meant.insert(0, m["r"])
            out.said.insert(0, m["r"])
            out.marked = True
            continue
        if _AGAINST.search(clause):
            out.marked = out.marked or bool(re.match(r"^(?:not|don'?t)\b", clause, re.I))
            out.wrong.append(re.sub(r"^(?:not|never)(?: the| my| an?| with my| in)? ", "", clause, flags=re.I))
            continue
        if re.match(r"^that(?:'s| is|s| was)? (?:the|my|a) ", clause, re.I) and not set(
                w for w, _, _ in tokens(clause)) & TOOL_WORDS:  # "that's the office": what it did
            out.wrong.append(re.sub(r"^that(?:'s| is|s| was)? (?:the|my|a) ", "", clause, flags=re.I))
            continue
        out.said.append(clause)
        says = list(_SAID.finditer(clause))
        if says:
            out.marked = out.marked or bool(re.search(r"mean|said|meant|about", says[-1].group(0), re.I))
            clause = clause[says[-1].end():] or clause[:says[0].start()]
        out.meant.append(clause)
    out.meant = [c for c in (_IT_IS.sub("", _TAIL.sub("", c.strip(" ,.!"))).strip(" ,.!") for c in out.meant) if c]
    out.wrong = [c for c in (_TAIL.sub("", c).strip(" ,.!") for c in out.wrong) if c]
    return out if out.meant or out.wrong else None


def is_command(text: str) -> bool:
    """A whole request, not just the name of a thing."""
    return bool(re.match(r"^\W*(?:(?:can|could|would) you |please |i (?:want|need)(?: you)? to |just |go )*(?:turn|switch|shut|dim|"
                         r"brighten|set|put|add|remind|mark|finish|complete|cross|check|move|push|log|find|look|pull|search|show|"
                         r"create|start|stop|kill|track|run|play)\b", text, re.I)) and len(text.split()) > 2


# ------------------------------------------------------------------ one turn
@dataclass
class Turn:
    heard: str  # the request as it was first said
    text: str  # what to act on: the same, or with the meant words in place
    source: str = "chat"
    at: float = 0.0
    domain: str = "other"
    applied: list[int] = field(default_factory=list)  # lessons used on it
    word_offer: tuple[int, str, str, str] | None = None  # (lesson, the request put that way, right words, words matched)
    covered: bool = False  # a confirmed lesson fits it: the model's path runs, so the lesson is not skipped
    said: str = ""  # something to say before the answer ("Put back: desk lamp plug on.")
    undone: bool = False
    cancelled: bool = False
    failed: bool = False
    reply: str = ""
    asked: bool = False  # the reply was a question back
    ids: list[int] = field(default_factory=list)  # its undo journal rows
    tools: list[dict[str, Any]] = field(default_factory=list)
    touchy: bool = False  # it opened, sent or deleted something, or asked to
    learned: list[int] = field(default_factory=list)
    follows: "Turn | None" = None  # the request this one may be a better way of saying
    corrects: "Turn | None" = None  # the request this correction was about
    prev: "Turn | None" = None  # the turn before it, inside the window
    fixed: bool = False  # it was a spoken correction
    spoken: str = ""  # what the person said this time
    started: float = 0.0  # on the undo journal's clock
    note: str = ""  # "From now on, the lamp is the floor lamp."
    ask: str = ""  # a lesson that may fit, asked about instead of used: "The guest room, like last time?"
    maybe: tuple[int, str, str] | None = None  # (lesson, the request with it put in, the words it matched)
    offer: tuple[int, str] | None = None  # a lesson that may fit, offered after the normal answer: (lesson, request with it)

    def say(self, reply: str) -> str:
        """The reply with what a correction changed around it."""
        return " ".join(x for x in (self.said, reply.strip(), self.note) if x)


async def _no_names(_domain: str) -> Iterable[str]:
    return ()


class Corrections:
    """Catches corrections, keeps them as lessons, and puts them into the requests that follow."""

    def __init__(self, store: MemoryStore, undo: Any = None, names: Names | None = None, bus: Any = None) -> None:
        self.store, self.db, self.undo, self.bus = store, store.db, undo, bus
        self.names = names or _no_names
        self.drop_draft: Callable[[], None] | None = None  # lets go of a workout line held by the wrong reading
        self.reads: Callable[[str], bool] = lambda name: False  # is this tool a plain read? (set by the app)
        self.instant_fix: Callable[[str, str], bool] = lambda text, heard: False  # "no, Friday": cos/lastturn.py has that one
        self._last: dict[str, Turn] = {}
        self._asks, self._requests = 0, 0  # a lesson that may fit is asked about at most once in ten requests
        # which lesson a request means, when no word says so: the warm local model picks a number (app.py wires it)
        self.pick: Callable[[str, str], Awaitable[int | None]] | None = None
        self.pick_ms: list[float] = []  # how long each pick took, for the replay's report
        self._mentioned: tuple[list[int], float] = ([], 0.0)
        self.filled: list[int] = []  # setting lessons put into tool calls since the request began
        self.meant: set[int] = set()  # setting lessons this request is about by meaning, not by its words
        self.meaning: set[str] = {"families", "embed", "yesno"}  # the ways that may match by meaning
        self.embed: Callable[[list[str]], Awaitable[list[list[float]] | None]] | None = None  # set by app.py, optional
        # a correction is only a candidate until the person says yes to keeping it: one open question per session
        self._offers: dict[str, dict[str, Any]] = {}
        self.quiet: Callable[[], bool] = lambda: False  # quiet hours: nothing is asked out loud (app.py wires it)
        self.questions = 0  # questions asked, for the replay's report

    # ------------------------------------------------------------ the store
    @staticmethod
    def _fmt(row: dict[str, Any]) -> dict[str, Any]:
        try:
            facts = json.loads(row.get("evidence") or "{}")
        except ValueError:
            facts = {}
        return {"id": int(row["id"]), "text": row["content"], "status": row["status"], "uses": int(row.get("uses") or 0),
                "at": row["updated_at"], **{k: facts.get(k) for k in ("whole", "domain", "wrong", "right", "how", "heard",
                                                                     "correction", "used", "doubt", "figures", "cues", "put",
                                                                     "tool", "arg", "value", "ident", "rule")}}

    def lessons(self, status: str = "active", kinds: str = "words") -> list[dict[str, Any]]:
        """The lessons in force, newest first. Ones that went unused too long are let go here. ``kinds``: "words" (what
        a name means), "settings" (a value for one setting) or "all"."""
        out, now = [], self.store._time()
        for row in self.store.list(kind=LESSON, status=status, limit=500):
            if str(row.get("key") or "").startswith("candidate:"):
                continue  # not said yes to: never a lesson, whatever its status says
            item = self._fmt(row)
            if not item["wrong"] or not item["right"]:
                continue
            keep = FADE_DAYS_USED if item["uses"] >= 3 else FADE_DAYS
            if now - max(float(item["at"] or 0), float(item["used"] or 0)) > keep * 86400:
                self.store.forget(item["id"])
                continue
            if kinds == "all" or (item["how"] == "setting") == (kinds == "settings"):
                out.append(item)
        return out

    def _write(self, lesson_id: int, **facts: Any) -> None:
        row = self.db.one("SELECT evidence FROM memories WHERE id=?", (lesson_id,))
        if row is not None:
            self.db.execute("UPDATE memories SET evidence=? WHERE id=?",
                            (json.dumps({**json.loads(row["evidence"] or "{}"), **facts}), lesson_id))

    def learn(self, where: str, wrong: str, right: str, how: str, heard: str, correction: str, whole: bool = False,
              sure: bool = True, put: str = "", confirmed: bool = False) -> int | None:
        """Keep one lesson as a candidate, to be asked about. The newest about the same words replaces the older one
        once the person says yes. An unsure one waits (proposed, never applied) until the same thing happens again.
        ``confirmed`` only where the person has just said yes to it."""
        from ..cos.instant import _LEAD as WAKE

        # the wake word and "please" are how a request is said, never what it is about
        wrong, right, heard, put = (re.sub(WAKE, "", " ".join(x.split()), flags=re.I).strip(" ,.!?")
                                    for x in (wrong, right, heard, put))
        wrong = _trim(wrong.lower())
        if len(wrong.split()) > 5 and not whole:
            return None  # a whole sentence is not a nickname
        if re.search(r"\b(?:cancel|undo|scrap|never ?mind|lol|oops|stop)\b", wrong):
            return None  # "cancel that" is a stop, never a name for anything
        if not re.sub(WAKE, "", f"{wrong}, x", flags=re.I).strip(" ,x"):
            return None  # only the wake word: "Basil" is never a nickname for anything
        if not wrong or not right or wrong == right.lower() or sensitive(right, where == "new") or sensitive(wrong, where == "new") \
                or "zz-test" in heard:
            return None
        # two requests that are the same words in another order are one
        name = " ".join(sorted(content(wrong))) if whole else " ".join(one(w) for w, _, _ in tokens(wrong))
        key = f"lesson:{where}:{name}"
        old = self.db.one("SELECT * FROM memories WHERE key=? AND kind=?", (key, LESSON))
        if old is not None and not sure:
            was = self._fmt(old)
            if was["status"] == "active":
                return None  # a guess never replaces what the person said
            sure = (was["right"] or "").lower() == right.lower()
        scope = {"house": " in the house", "tasks": " for tasks", "workouts": " in a workout",
                 "documents": " for documents"}.get(where, "")
        text = (f'"{wrong}" means "{right}".' if whole else
                f'When I hear "{wrong}"{scope}, it\'s "{right}".' if how == "heard" else
                f'"{wrong[:1].upper()}{wrong[1:]}"{scope} means "{right}".')
        cues = sorted(set(stems(heard if whole else wrong)))
        facts = {"whole": whole, "cues": cues, "put": "" if sensitive(put, where == "new") else put.strip(" .!?"), "domain": where, "wrong": wrong, "right": right, "how": how, "heard": heard[:200],
                 "correction": correction[:200], "used": 0, "doubt": 0, "figures": sorted(figures(heard)) if whole else []}
        facts["ask"] = f'Want me to take "{wrong}" as "{right}" from now on?'
        facts["use"], facts["for"] = f'"{right}"', f' for "{wrong}"'
        if not sure:
            lesson_id = self.store.remember(text, kind=LESSON, tags=["lesson", where], importance=0.6, source="correction",
                                            key=key, provenance="inferred", status="proposed", evidence=json.dumps(facts))
            self.db.execute("UPDATE memories SET status='proposed', uses=0 WHERE id=?", (lesson_id,))
            return None
        return self._save(text, key, facts, ["lesson", where], confirmed)

    def _save(self, text: str, key: str, facts: dict[str, Any], tags: list[str], confirmed: bool) -> int:
        """The one place a lesson is written. Unconfirmed, it is a candidate: its own key, never active, so nothing
        uses it; only ``_confirm`` (the person's yes to the question) writes it as a lesson."""
        if not confirmed:
            facts = {**facts, "key": key, "tags": tags}
            lesson_id = self.store.remember(text, kind=LESSON, tags=tags, importance=0.6, source="correction",
                                            key=f"candidate:{key}", provenance="inferred", status="proposed",
                                            evidence=json.dumps(facts))
            self.db.execute("UPDATE memories SET status='proposed', uses=0, updated_at=? WHERE id=?",
                            (self.store._time(), lesson_id))
            return lesson_id
        lesson_id = self.store.remember(text, kind=LESSON, tags=tags, importance=0.6, source="correction", key=key,
                                        provenance="stated", evidence=json.dumps(facts))
        self.db.execute("UPDATE memories SET status='active', uses=0 WHERE id=?", (lesson_id,))
        return lesson_id

    def _confirm(self, ids: Iterable[int]) -> list[int]:
        """The person said yes to the question: the candidates become lessons."""
        saved = []
        for cid in ids:
            row = self.db.one("SELECT * FROM memories WHERE id=? AND kind=? AND key LIKE 'candidate:%'", (int(cid), LESSON))
            if row is None:
                continue
            facts = json.loads(row["evidence"] or "{}")
            key, tags = facts.pop("key"), facts.pop("tags", ["lesson"])
            self.store.forget(int(cid))
            saved.append(self._save(row["content"], key, facts, tags, confirmed=True))
        if saved:
            self._mentioned = (saved, self.store._time())
        return saved

    def _drop_candidates(self, ids: Iterable[int] = ()) -> None:
        """No yes: nothing is kept. Also clears candidates left over from a question nobody answered."""
        for cid in ids:
            self.db.execute("DELETE FROM memories WHERE id=? AND kind=? AND key LIKE 'candidate:%'", (int(cid), LESSON))
        open_ids = [i for o in self._offers.values() for i in o.get("ids", [])]
        old = self.store._time() - WINDOW_S
        for row in self.db.query("SELECT id FROM memories WHERE kind=? AND key LIKE 'candidate:%' AND updated_at<?",
                                 (LESSON, old)):
            if int(row["id"]) not in open_ids:
                self.store.forget(int(row["id"]))

    def forget(self, lesson_id: int) -> dict[str, Any] | None:
        row = self.db.one("SELECT * FROM memories WHERE id=? AND kind=?", (int(lesson_id), LESSON))
        if row is None:
            return None
        self.store.forget(int(lesson_id))
        self._mentioned = ([i for i in self._mentioned[0] if i != int(lesson_id)], self._mentioned[1])
        return self._fmt(row)

    def _doubt(self, ids: Iterable[int]) -> None:
        """Undone right after it was used: once may be a changed mind, twice is a wrong lesson."""
        for item in self.lessons(kinds="all"):
            if item["id"] in ids:
                if int(item["doubt"] or 0) >= 1:
                    self.store.forget(item["id"])
                else:
                    self._write(item["id"], doubt=1)

    # ------------------------------------------------------------ using them
    async def apply(self, text: str) -> tuple[str, list[int]]:
        """``text`` with the meant words in place of misread ones, and which lessons did it."""
        raw = str(text or "")
        if not raw.strip() or len(raw) > 400 or sensitive(raw, writes=domain(raw) == "new"):
            return raw, []
        items = [i for i in self.lessons() if int(i["doubt"] or 0) < 1]  # one undone after a use is only offered
        if not items:
            return raw, []
        same_words = " ".join(raw.lower().split()).strip(" .!?")
        for item in items:
            if item["put"] and same_words == " ".join((item["heard"] or "").lower().split()).strip(" .!?"):
                return say_once(item["put"]), [item["id"]]  # word for word what was put right before
        where, asks, mine = domain(raw), bool(_QUESTION.match(raw)), sorted(set(stems(raw)))
        # the same part of life; a question that says nothing else may be about a paper
        items = [i for i in items if i["domain"] == where or asks and where in ("other", "documents")
                 and i["domain"] == "documents"]
        real: dict[str, list[str]] = {}

        async def named(item: dict[str, Any]) -> bool:
            """The request names another real thing outright: "I finished fixing the fence" isn't just "the fence"."""
            if item["domain"] not in real:
                real[item["domain"]] = await self._names(item["domain"])
            mine, its = set(_every(raw)), set(_every(f"{item['wrong']} {item['heard']}"))
            return any(set(_every(n)) <= mine and not set(_every(n)) <= its for n in real[item["domain"]])

        taken: list[tuple[int, int, str]] = []
        used: list[int] = []
        for item in sorted((i for i in items if not i["whole"]), key=lambda i: -len(i["wrong"])):
            if self._has(raw, item["right"]):
                continue
            if item["domain"] not in ("house", "documents") and item["how"] != "heard" and \
                    _another(raw, set(stems(item["wrong"])), f"{item['heard']} {item.get('correction') or ''}"):
                continue  # "a light beer" is not the beer the lesson is about
            exact = set(stems(item["heard"])) == set(mine)
            spots = self._places(raw, item, exact)
            for start, end in spots:
                if any(not (end <= s or start >= e) for s, e, _ in taken) or item["how"] != "heard" and await named(item):
                    continue
                right = item["right"]
                if item["how"] != "heard" and len(item["wrong"].split()) > 3:
                    return self._hint(item["domain"], raw, right), [item["id"]]
                if item["how"] != "heard" and (item["domain"] == "documents" and (
                        asks or not _FIND.search(raw) or not {w for w, _, _ in tokens(item["wrong"])} & DOCS and len(self._runs(raw)) > 1)
                        or item["domain"] == "house" and not _SWITCH.search(raw)):
                    return self._hint(item["domain"], raw, right), [item["id"]]
                if item["domain"] == "house" and raw[:start].lower().endswith(" my "):
                    start, right = start - 3, f"the {right}"
                if item["domain"] == "tasks" and (m := re.search(r"\b(?:the|my|that|a) $", raw[:start], re.I)):
                    start = m.start()  # a title reads better without: "I finished paint the fence"
                if item["domain"] == "house":
                    start, end, right = self._no_echo(raw, start, end, right)
                taken.append((start, end, right))
                used.append(item["id"])
            cues = item["cues"] or []
            few = len(cues) - (len(cues) > 2)
            if not spots and not used and item["how"] != "heard" and (exact or len(cues) > 1 and len(
                    set(cues) & set(mine)) >= few) and not await named(item):
                return self._hint(item["domain"], raw, item["right"]), [item["id"]]
        if used:
            for start, end, right in sorted(taken, reverse=True):
                raw = raw[:start] + right + raw[end:]
            return raw, list(dict.fromkeys(used))
        for item in (i for i in items if i["whole"]):
            cues = item["cues"] or []
            if " ".join(raw.lower().split()).strip(" .!?") == item["wrong"]:
                return item["right"], [item["id"]]
            same = cues == mine and _turned(raw) in ("", _turned(item["heard"])) and (
                asks == bool(_QUESTION.match(item["heard"])) or where != "other")
            need = cues and set(cues) <= set(mine) and _NEED.search(raw) and _NEED.search(item["heard"])
            if cues and set(item["figures"] or []) == figures(raw) and (same or need) and not await named(item):
                return item["right"], [item["id"]]
        return raw, []

    @staticmethod
    def _no_echo(raw: str, start: int, end: int, right: str) -> tuple[int, int, str]:
        """Put "porch light" in for "outside" in "the outside light" without saying "light" twice: the word after the
        spot, or "the light in" before it, already says what the meant name ends with (D27-6: "turn on the outside
        light" came out "turn on the porch light light")."""
        words = right.split()
        if len(words) < 2:
            return start, end, right
        tail = one(words[-1].lower())
        nxt = next(((w, s, e) for w, s, e in tokens(raw) if s >= end), None)
        if nxt and not raw[end:nxt[1]].strip() and one(nxt[0]) == tail:
            return start, nxt[2], " ".join(words[:-1] + [raw[nxt[1]:nxt[2]]])  # "outside lights": "porch lights"
        before = re.search(r"\b(\w+) in (?:the )?$", raw[:start], re.I)
        if before and one(before.group(1).lower()) == tail:
            return start, end, " ".join(words[:-1])  # "the light in the back room": "the light in the bedroom"
        return start, end, right

    @staticmethod
    def _hint(where: str, raw: str, right: str) -> str:
        """The request with the meaning beside it, where the misread words can't just be swapped."""
        raw = raw.strip(" .!?")
        if where == "documents":
            return f"find the {right}" if re.match(r"\W*where\b", raw, re.I) else f"look in the {right}: {raw}"
        if where == "house" and not _SWITCH.search(raw):
            return Corrections._compose(where, raw, right)
        return f"{raw}, I mean {'' if where == 'tasks' else 'the '}{right}"

    @staticmethod
    def _has(text: str, right: str) -> bool:
        words = [one(w) for w, _, _ in tokens(right)]
        said = [one(w) for w, _, _ in tokens(text)]
        return any(said[i:i + len(words)] == words for i in range(len(said) - len(words) + 1))

    @staticmethod
    def _places(text: str, item: dict[str, Any], exact: bool = False) -> list[tuple[int, int]]:
        """Where the misread words stand alone in ``text``. "The desk lamp", "lamp oil" and "the lamp in the den" say
        more than "the lamp" did, so a lesson about "the lamp" leaves them be. A misheard word is wrong wherever it
        turns up."""
        toks, words = tokens(text), [w for w, _, _ in tokens(item["wrong"])]
        base, n, out = [one(w) for w in words], len(words), []
        for i in range(len(toks) - n + 1):
            here = [t[0] for t in toks[i:i + n]]
            if [one(w) for w in here] != base:
                continue
            start, end = toks[i][1], toks[i + n - 1][2]
            if item["how"] != "heard" and not exact:
                if item["domain"] == "house" and (here[-1] != one(here[-1])) and words[-1] == one(words[-1]):
                    continue  # "the lamps" is all of them
                if i and not text[toks[i - 1][2]:start].strip() and not _plain(toks[i - 1][0]) and toks[i - 1][0] not in DOCS:
                    continue
                if item["domain"] == "house" and i + n < len(toks) and not re.search(r"[,.;:!?]", text[end:toks[i + n][1]]):
                    after = toks[i + n][0]
                    if not _plain(after) and after not in ("document", "documents", "paper", "papers", "paperwork") and not (
                            item["domain"] == "documents" and words[-1] in DOCS):
                        continue
                    if after in QUALIFIES:
                        tail = [t[0] for t in toks[i + n + 1:i + n + 4] if t[0] not in DET]
                        if after in ("upstairs", "downstairs", "outside", "inside") or not tail or not (
                                _is_number(tail[0]) or tail[0] in DAYS or tail[0] in MEASURE | FILLER):
                            continue
                if any(t[0] in ("one", "ones") and k and not i < k <= i + n and not _plain(toks[k - 1][0]) for k, t in enumerate(toks)):
                    continue  # "the lamp, the tall one"
            out.append((start, end))
        return out

    # ------------------------------------------------------------ catching them
    async def _known(self, where: str, phrase: str) -> bool:
        want = sorted(_every(phrase))
        return bool(want) and any(sorted(_every(n)) == want for n in await self._names(where))

    async def _names(self, where: str) -> list[str]:
        try:
            return [str(n).replace("_", " ").lower() for n in await self.names(where)]
        except Exception:  # noqa: BLE001 - the house is away: nothing is known to be real, the words decide
            log.debug("names for lessons failed", exc_info=True)
            return []

    async def _kind(self, last: Turn, wrong: str, right: str, rule: bool = False, correction: str = "") -> str:
        """"heard" or "meant" when this is worth keeping, "" for a one-off."""
        if right == f"{wrong} lights":
            return "meant"
        if not _words_in(wrong) or not _words_in(right) or _words_in(wrong) == _words_in(right) and figures(wrong) == figures(right):
            return ""
        real = await self._known(last.domain, right) or bool(re.match(r"\d", wrong)) and right.startswith(wrong)
        if not real and (figures(wrong) or figures(right)):
            return ""  # another day, time or amount is this once
        closer = set(_every(wrong)) < set(_every(right)) and not _ONCE.search(correction)
        if await self._known(last.domain, wrong) and not (rule or closer):
            return ""  # it did as it was told; the person changed their mind
        if not rule and await self._did_as_named(last):
            return ""  # "turn on the porch light", the porch light came on, "no, the patio light": a changed mind too
        more = set(_words_in(right)) > set(_words_in(wrong))
        if not more and sounds_like(wrong, right):
            return "heard"
        free = last.domain == "new" and not _states(correction, wrong)  # an item's own words: "milk", then "oat milk", is this once
        return "" if free else "meant"

    def _used(self, last: Turn) -> str:
        """What the last request touched, as plain words: the thing that was NOT meant."""
        titles = [m for c in last.tools if last.domain == "tasks"
                  for m in re.findall(r'"title": ?"([^"]+)"', str(c.get("result") or "")[:2000])[:1]]
        return " | ".join([*titles, *(str(v) for c in last.tools for v in (c.get("input") or {}).values() if isinstance(v, str)),
                           *(self._labels(last) or ([] if last.tools else [last.reply]))]).lower().replace("_", " ")

    async def _target(self, last: Turn, fix: Fix) -> str:
        """``_named``, in the request's own part of life or, when that isn't known or it's the wrong one, in any."""
        if last.domain in AREAS:
            name = await self._named(last, fix, last.domain)
            if name:
                return name
        found = {}
        for area in AREAS:
            if area != last.domain and (name := await self._named(last, fix, area, whole=last.domain in AREAS)):
                found[area] = name
        if len(found) > 1:  # in full beats in part
            said = _every(" . ".join(fix.said or fix.meant))
            found = {a: n for a, n in found.items() if _inside(_every(n), said)} or found
            longest = max(len(_every(n)) for n in found.values())
            found = {a: n for a, n in found.items() if len(_every(n)) == longest}
        if len(found) != 1:
            return ""
        last.domain, name = next(iter(found.items()))
        return name

    async def _named(self, last: Turn, fix: Fix, area: str, whole: bool = False) -> str:
        """The real thing a correction names: in full ("the floor lamp"), by the part that tells it apart ("the
        quarterly one"), or as "the other one" when there are just two. "" when that can't be told."""
        names = list(dict.fromkeys(await self._names(area)))
        meant, against = " . ".join(fix.said or fix.meant), set(stems(" ".join(w.lstrip("=") for w in fix.wrong)))
        used = self._used(last)
        said, others = stems(meant), re.search(r"\b(?:other|different)\b", meant, re.I)
        full = [n for n in names if _inside(_every(n), _every(meant))]
        full = [n for n in full if not any(n != m and _inside(_every(n), _every(m)) for m in full)]
        if len(full) > 1:
            full = [n for n in full if n not in used] or full
        if (others or _RULE.search(meant)) and len(full) == 1 and full[0] in used and set(stems(full[0])) <= set(stems(last.heard)):
            full = []  # "the romanian ones, that's what my deadlifts always are" is not about the deadlift it did
        if len(full) == 1:
            return full[0]
        if full or whole:
            return ""
        heads = stems(last.heard)
        if others and set(said) <= set(heads) or not meant:
            noun = said or heads
            kin = [n for n in names if set(stems(n)) & set(noun)]
            left = [n for n in kin if not re.search(rf"\b{re.escape(n)}\b", used) and not (
                against - set(noun) and set(stems(n)) & (against - set(noun)))]
            return left[0] if len(left) == 1 and len(kin) > 1 else ""
        # the part that tells it apart: shared by the fewest names, and not by the one that was used
        best: dict[str, float] = {}
        for name in names:
            own = set(stems(name))
            hit = (own & set(said)) - against
            if hit and not (re.search(rf"\b{re.escape(name)}\b", used) and len(names) > 1):
                best[name] = sum(1 / sum(w in stems(n) for n in names) for w in hit) + 0.2 * len(own & set(heads))
        top = sorted(best, key=lambda n: -best[n])
        return top[0] if top and (len(top) == 1 or best[top[0]] > best[top[1]]) else ""

    def _labels(self, last: Turn) -> list[str]:
        if not last.ids:
            return []
        marks = ",".join("?" * len(last.ids))
        return [r["label"] for r in self.db.query(f"SELECT label FROM undo_journal WHERE id IN ({marks})", tuple(last.ids))]

    async def _resolve(self, last: Turn, fix: Fix, said: str = "") -> tuple[str, str, str]:
        """(misread words, meant words, the whole request put right). Blank where it can't be told."""
        heard = last.heard
        defined = next((w[1:] for w in fix.wrong if w.startswith("=")), "")
        at = re.search(rf"\b(?:(?P<det>the|my|a|an) )?{re.escape(defined)}\b", heard, re.I) if defined else None
        named = [m.group(1) for c in fix.meant if (m := re.match(r"(?i)(?:title|label|call|name) it (.+)", c))]
        if at and named and not {w for w, _, _ in tokens(fix.meant[0])} <= {w for w, _, _ in tokens(named[0])}:
            # "... is his reference letter. title it write Rob's reference letter": the title is the answer
            return defined.lower(), named[0], heard[:at.start(0)] + named[0] + heard[at.end(0):]
        told = said or " ".join(fix.said)  # "the boss is Priya": the words it defines with
        if at and fix.meant and last.domain != "documents" and not is_command(fix.meant[0]) and not re.search(r"\d", fix.meant[0]) \
                and len(fix.meant[0].split()) <= MAX_PHRASE and re.search(  # documents: the real file names settle it below
                    rf"(?i)\b{re.escape(defined)}\s*(?:=|is|are|means)\s+(?:(?:the|my|a|an)\s+)?"
                    rf"{re.escape(re.sub(r'^(?:the|my|a|an) ', '', fix.meant[0], flags=re.I))}", told):
            # "the boss is Priya", "the good bread = sourdough": the person says what the words stand for
            bare = re.sub(r"^(?:the|my|a|an) ", "", fix.meant[0], flags=re.I)
            keep = at["det"] and bare != fix.meant[0]  # "the den" is "the office"; "the boss" is "Priya"
            return defined.lower(), bare if keep else fix.meant[0], \
                heard[:at.start(0) + (len(at["det"]) + 1 if keep else 0)] + (bare if keep else fix.meant[0]) + heard[at.end(0):]
        for part in fix.meant:
            tool = self._as_tool(heard, part)
            if not tool:
                continue
            right = await self._target(last, fix)
            if right and tool.startswith("mark "):
                break  # "renew registration. that's done"
            if last.domain == "documents":
                names = [n for n in await self._names("documents") if set(content(n)) <= set(content(heard)) and content(n)]
                right = right or (names[0] if len(names) == 1 else "")
            wrong = self._slot(heard, "", right) if right else ""
            if not wrong:
                return "", "", tool
            if last.domain == "workouts":
                tool = re.sub(rf"\b{re.escape(wrong)}\b", right, tool, count=1, flags=re.I)
            return wrong, right, self._hint("documents", heard, right) if last.domain == "documents" else tool
        defined = next((w[1:] for w in fix.wrong if w.startswith("=")), "")
        runs = self._runs(heard)
        only = heard[runs[0][0][1]:runs[0][-1][2]] if len(runs) == 1 else ""
        if only and fix.meant and {w for w, _, _ in tokens(fix.meant[0])} - DET <= {"light", "lights"} and \
                last.domain == "house" and await self._known("house", only):
            at = re.search(rf"\b{re.escape(only)}\b", heard, re.I)  # "the lights, not the radio" about "the kitchen"
            return only.lower(), f"{only} lights", heard[:at.start()] + f"{only} lights" + heard[at.end():]
        named = next((re.sub(r"\s+ones?$", "", w, flags=re.I) for w in fix.wrong if not w.startswith("=")), "")
        right, part = await self._target(last, fix), ""
        if right:
            part = next((p for p in fix.said if is_command(p) and _inside(_every(right), _every(p))), "")
        else:
            for part in fix.meant:
                if is_command(part):
                    text = self._with_object(heard, part)
                    if not re.search(r"\b(?:ones?|it|that)\b", text, re.I):
                        return (*await self._align(last, text, self._echo(heard, fix, part)), text)
            right, part = await self._plain_words(last, fix, defined), ""
            if not right:
                return "", "", ""
        wrong = self._slot(heard, defined or self._echo(heard, fix, right) or named, right)
        at = re.search(rf"\b{re.escape(wrong)}\b", heard, re.I) if wrong else None
        if at is None:  # "log a 30 minute run", for a ride
            there = [n for n in await self._names(last.domain) if re.search(rf"\b{re.escape(n)}\b", heard, re.I)]
            wrong = there[0] if len(there) == 1 else ""
            at = re.search(rf"\b{re.escape(wrong)}\b", heard, re.I) if wrong else None
        if at is None:
            if not await self._known(last.domain, right):
                return "", "", self._compose(last.domain, heard, right)
            return "", right, part or self._hint(last.domain, heard, right)
        if last.domain == "house" and not _SWITCH.search(heard) or last.domain == "documents" and _QUESTION.match(heard):
            return wrong, right, self._hint(last.domain, heard, right)
        return wrong, right, heard[:at.start()] + right + heard[at.end():]

    @staticmethod
    def _echo(heard: str, fix: Fix, right: str) -> str:
        """The words of the request that the correction takes up again: "... the furnace manual, that's the heater"."""
        ours = set(stems(right))
        for part in (*fix.wrong, *fix.meant):
            got = [w for w in content(part.lstrip("=")) if w in content(heard) and stem(w) not in ours]
            if got and _span(heard, got):
                return " ".join(got)
        return ""

    async def _plain_words(self, last: Turn, fix: Fix, defined: str) -> str:
        """What was meant when it isn't the name of a known thing: a day, an amount, a misheard word, or the same noun
        told apart."""
        head = content(last.heard)[-1:]
        for part in sorted(fix.meant, key=lambda p: len(p.split())):
            part = re.sub(r"^(?:the|my|a|an|to|for|in|on|at)\s+", "", part, flags=re.I).strip()
            if not part or len(part.split()) > MAX_MEANT or re.search(r"\b(?:other|different|it|that)\b", part, re.I):
                continue
            if {w for w, _, _ in tokens(part)} <= {"document", "file", "paper"}:
                continue
            part = re.sub(r"\bones?$", head[0], part, flags=re.I) if head else part
            if figures(part) and len(tokens(part)) - len(figures(part)) <= 1:
                return part
            if not content(part):
                continue
            if fix.marked or sounds_like(part, self._slot(last.heard, "", part) or "-"):
                return part
        return ""

    async def _align(self, last: Turn, text: str, echo: str = "") -> tuple[str, str]:
        """(misread words, meant words) between the request and the same one said better."""
        names = [n for n in await self._names(last.domain) if _inside(_every(n), _every(text))]
        name = max(names, key=len, default="")
        pair = difference(last.heard, text)
        if pair and not (name and not set(content(name)) & set(content(last.heard)) and len(pair[1].split()) > 3):
            return pair
        if name and last.domain == "documents" and (slot := self._slot(last.heard, echo, name)):
            return slot, name
        runs = self._runs(last.heard)
        switching = last.domain not in ("house", "other") or bool(_SWITCH.search(last.heard))
        if name and len(runs) == 1 and switching:
            was = last.heard[runs[0][0][1]:runs[0][-1][2]].lower()
            return was, f"{was} {name}" if _is_number(was) else name  # "my 5k" is a 5k run
        return "", ""

    @staticmethod
    def _compose(where: str, heard: str, right: str) -> str:
        """A request of its own for a nickname that had no verb: "movie time", for the floor lamp."""
        if where in ("house", "other"):
            light = "" if re.search(r"\b(?:lights?|lamp|fan|heater|maker|purifier|tree|radio)\b", right) else " lights"
            return f"turn {_turned(heard) or 'on'} the {right}{light}"
        return f"find the {right}" if where == "documents" else ""

    @staticmethod
    def _runs(heard: str) -> list[list[tuple[str, int, int]]]:
        """The things a request names: stretches of words that aren't there to hold the sentence together."""
        toks, runs = tokens(heard), [[]]
        for k, t in enumerate(toks):
            if t[0] == "of" and runs[-1] and k + 1 < len(toks) and not _plain(toks[k + 1][0]):
                runs[-1].append(t)  # "end of quarter"
            elif t[0] in ("thing", "things", "stuff") and runs[-1]:
                runs[-1].append(t)
                runs.append([])
            elif t[0] in ("i", "b", "c", "r") and k and toks[k - 1][0] in DET and k + 1 < len(toks):
                runs[-1].append(t)  # "the i appointment"
            elif re.fullmatch(r"\d+k", t[0]) and (not k or toks[k - 1][0] in DET):
                runs[-1].append(t)  # "my 5k"
            elif _plain(t[0]) and not (t[0] in GENERIC and k + 1 < len(toks) and not _plain(toks[k + 1][0])):
                runs.append([])  # (but "the lights bill" is one thing)
            else:
                runs[-1].append(t)
        for r in runs:
            while len(r) > 1 and r[-1][0] == "back":
                r.pop()  # "push the renewal back a week"
        return [r for r in runs if r]

    def _about(self, heard: str) -> str:
        """The words that say which thing was asked for, when no one stretch stands out: the ones with "the" or "my"
        in front, else all of them."""
        toks, runs = tokens(heard), self._runs(heard)
        led = [r for r in runs if any(t[1] == r[0][1] and k and toks[k - 1][0] in DET for k, t in enumerate(toks))]
        kind = [r for r in runs if re.match(r" (?:lights?|lamp|thing|stuff|one)\b", heard[r[-1][2]:], re.I)]
        pick = (kind or led or runs or [[]])[0]
        return " ".join(t[0] for t in pick)

    def _slot(self, heard: str, named: str, meant: str) -> str:
        """The words in ``heard`` that ``meant`` stands in for: the ones named as wrong, the day or number, one that
        sounds like it, the one that shares a word with it, or the only thing the request names."""
        toks = tokens(heard)
        for group in (DAYS, None):
            hits = [w for w, _, _ in toks if (w in group if group else _is_number(w))]
            new = [w for w, _, _ in tokens(meant) if (w in group if group else _is_number(w))]
            if new and len(new) == len(tokens(meant)) and hits:
                return hits[0] if len(hits) == 1 else ""
        goal = re.sub(r"[^a-z]", "", meant.lower())
        best, at = 0.8, None  # several words run together or apart: "lap pull down", "dead lips"
        for i in range(len(toks)):
            for j in range(i + 1, min(len(toks), i + 4) + 1):
                got = re.sub(r"[^a-z]", "", heard[toks[i][1]:toks[j - 1][2]].lower())
                ratio = SequenceMatcher(None, got, goal).ratio()
                if len(got) > 4 and best < ratio < 1 and got not in goal and goal not in got and stem(got) != stem(goal):
                    best, at = ratio, (toks[i][1], toks[j - 1][2])
        if at:
            return heard[at[0]:at[1]].lower()
        runs = self._runs(heard)
        spans = [(r[0][1], r[-1][2]) for r in runs]
        if content(named) and (at := _span(heard, content(named))):
            s, e = next(((s, e) for s, e in spans if s <= at[0] and at[1] <= e), at)
            return heard[s:e].lower() if sounds_like(heard[s:e], meant) or not sounds_like(named, meant) else heard[at[0]:at[1]].lower()
        want = len(content(meant))
        near = [(r[i][1], r[i + n - 1][2]) for r in runs for n in {want, want + 1, 1} for i in range(len(r) - n + 1) if n > 0]
        alike = [heard[s:e] for s, e in near if sounds_like(heard[s:e], meant)]
        mine = [r for r in runs if set(stems(" ".join(t[0] for t in r))) & set(stems(meant))
                or any(len(t[0]) > 3 and t[0] in meant.lower() for t in r)]
        if alike and not (mine and len(mine[0]) < want):
            return max(alike, key=lambda w: SequenceMatcher(None, w.lower(), meant.lower()).ratio()).lower()
        paper = [r for r in runs if {t[0] for t in r} & DOCS]
        pick = mine[0] if len(mine) == 1 else runs[0] if len(runs) == 1 else paper[0] if len(paper) == 1 else None
        if pick in paper and domain(heard) == "documents":  # "insurance deductible", for the car insurance: "insurance"
            ours = [k for k, t in enumerate(pick) if t[0] in DOCS and stem(t[0]) in stems(meant)]
            pick = pick[:ours[-1] + 1] if ours else pick
        if pick is None or len(pick) > MAX_PHRASE or any(r[0] is not pick[0] and r[0][1] == toks[0][1] for r in runs):
            return ""
        end = pick[-1][2]
        after = re.match(r" lights?\b", heard[end:], re.I)
        if after and {one(w) for w, _, _ in tokens(meant)} & {"lamp", "fan", "heater", "tree"}:
            end += after.end()  # "the reading light" is the reading lamp
        return heard[pick[0][1]:end].lower()

    @staticmethod
    def _object(heard: str) -> str:
        """The thing a request is about: "oat milk" in "add oat milk to my list"."""
        m = re.match(r"^\W*(?:(?:can|could|would) you |please |hey |(?:at some point )?(?:i|we) (?:really )?(?:need|want|should|have|ought|"
                     r"gotta|must)(?: you)?(?: to)? |make sure (?:that )?(?:i|we) |do )*(?:add|put|remind me(?: to| about)?|create(?: a)?"
                     r"(?: task| reminder)?(?: to)?|get|grab|jot down|(?:make a )?note(?: down| of)?|remember(?: to)?|track|set a "
                     r"(?:task|reminder)(?: to| for)?|(?:don't|do not|never) (?:let me )?forget(?: to| about)?|make a (?:note|task) "
                     r"(?:to|about|of)|(?:we're|we are|i'm|we|i) (?:almost |nearly )?(?:out of|low on|running (?:low on|out of)|ran out of)|"
                     r"there(?:'s| is| are) no(?: more)?)\s+(?:a task to |a reminder to |to )?(?P<what>.+?)"
                     r"(?:\s+(?:to|on|onto|in|down|for) (?:the|my|our) .*(?:list|tasks?|to-?dos?|reminders?|notes?))?"
                     r"(?:\s+(?:down|please|too|left|at some point|sometime))*\W*$", heard, re.I)
        if m:
            return m["what"].strip()
        m = re.match(r"^\W*(?:at some point )?(?:(?:i|we) )?(?:really )?(?:need|want|should|have|ought|gotta|must)(?: to)? (?P<what>.+?)"
                     r"(?: at some point| sometime| soon)?\W*$", heard, re.I)
        return re.sub(r"^to ", "", m["what"].strip()) if m else ""

    def _with_object(self, heard: str, text: str) -> str:
        """"Put it on the shopping list" with what "it" was."""
        what = self._object(heard)
        return re.sub(r"\b(?:it|that|this)\b", lambda _: what, text, count=1, flags=re.I) if what else text

    def _as_tool(self, heard: str, meant: str) -> str:
        """"As a reminder", "on the shopping list": the same thing, put where it belongs."""
        what = self._object(heard)
        words = {w for w, _, _ in tokens(meant)}
        if words & {"mark", "done", "finished", "already"} and words & {"have", "one", "it", "done"} and _DONE.search(heard):
            about = [heard[r[0][1]:r[-1][2]] for r in self._runs(heard)]
            return f"mark the {about[0]} as done" if about else ""
        if words & {"workout", "exercise"} and not is_command(heard):
            return f"log {heard}"
        if words & {"document", "documents", "files", "papers"} and len(heard.split()) < 8 and not is_command(heard):
            return f"find the {re.sub(r'^(?:the|my|a) ', '', heard, flags=re.I)}"
        if not what or not words & TOOL_WORDS or re.search(r"\b(?:won'?t|wont|can'?t|isn'?t|not|why'?s|never)\b", meant, re.I):
            return ""
        if len(words - TOOL_WORDS - FUNCTION - GENERIC) > 2:
            return ""
        if words & {"shopping", "grocery", "groceries"}:
            return f"add {what} to the shopping list"
        if words & {"reminder", "reminders", "remind"}:
            return f"remind me {'to' if self._is_deed(what) else 'about'} {what}"
        if words & {"task", "tasks", "todo", "to-do", "to-dos", "list"}:
            return f"add {what} to my to-do list"
        return ""

    @staticmethod
    def _is_deed(what: str) -> bool:
        return not re.match(r"(?:the|my|a|an|some)\b", what, re.I)

    async def _keep(self, last: Turn, wrong: str, right: str, whole_right: str, correction: str, sure: bool = True) -> list[int]:
        """Turn one put-right request into a lesson, if it is one."""
        if last.domain == "other":
            last.domain = {"new": "other"}.get(where := domain(whole_right), where)
        if right and not wrong and await self._known(last.domain, right):
            about = self._about(last.heard)
            if not content(about) or await self._literal(last) and not _RULE.search(correction):
                return []
            got = self.learn(last.domain, about, right, "meant", last.heard, correction, sure=sure, put=whole_right)
            return [got] if got else []
        if _states(correction, wrong):
            pass  # "the boss is Priya": the words it names stay as they are
        elif wrong and _defines(last.heard, correction, right) and (named := _echoed(last.heard, correction, right)):
            wrong = named  # "peepers. eyes. eye appointment.": the word it repeats is the one it explains
        elif wrong:
            wrong = _core(wrong, last.heard, f"{correction} {whole_right}", right)
        if wrong and not (set(content(right)) ^ set(content(wrong))) & {one(w) for w in TOOL_WORDS}:
            how = await self._kind(last, wrong, right, bool(_RULE.search(correction)), correction)
            got = self.learn(last.domain, wrong, right, how, last.heard, correction, sure=sure, put=whole_right) if how else None
            return [got] if got else []
        # nothing shared ("movie time"), or another kind of action: it holds for that very request only
        if whole_right and content(last.heard) and not await self._literal(last) and domain(whole_right) != "other" \
                and not (figures(whole_right) & DAYS) and not await self._literal(last) and sorted(content(whole_right)) != sorted(content(last.heard)):
            got = self.learn(last.domain, last.heard.strip(" .!?"), whole_right.strip(" .!?"), "meant", last.heard, correction,
                             whole=True, sure=sure)
            return [got] if got else []
        return []

    async def _did_as_named(self, last: Turn) -> bool:
        """The request named a real thing outright and that very thing is what was acted on. The misread word found
        in it ("porch" of "porch light") is part of a real name, not a word to point somewhere else (D27-6)."""
        said = f" {' '.join(content(last.heard))} "
        named = {" ".join(content(n)) for n in await self._names(last.domain) if content(n)
                 and f" {' '.join(content(n))} " in said}
        acted = {" ".join(content(str(v).replace("_", " "))) for call in last.tools
                 for v in (call.get("input") or {}).values() if isinstance(v, str)}
        return bool(named & acted)

    async def _literal(self, last: Turn) -> bool:
        """The request already named something real outright."""
        said = f" {' '.join(content(last.heard))} "
        return any(n and f" {' '.join(content(n))} " in said for n in await self._names(last.domain) if content(n))

    def _was_undone(self, last: Turn) -> bool:
        if last.undone or not last.ids:
            return last.undone
        marks = ",".join("?" * len(last.ids))
        return not self.db.query(f"SELECT id FROM undo_journal WHERE id IN ({marks}) AND status!='undone'", tuple(last.ids))

    async def before(self, text: str, source: str = "chat", session: str = "console") -> Turn:
        """Called with every request before anything acts on it. ``.text`` is what to act on."""
        now = self.store._time()
        turn = Turn(heard=str(text or ""), text=str(text or ""), source=source, at=now, spoken=str(text or ""),
                    started=self.undo._time() if self.undo is not None else now)
        self.filled = []
        if source not in PERSON_SOURCES or not turn.heard.strip() or len(turn.heard) > 400:
            return turn
        turn.domain = domain(turn.heard)
        last = self._last.get(session)
        if last is not None and now - last.at > WINDOW_S:
            last = None
        # what is written down is not an order: "add a task to call the bank", and "bank calls go on monday" after it
        turn.touchy = sensitive(turn.heard, writes=turn.domain == "new" or _rewrites(turn.heard, last))
        if last is not None:
            last.undone = self._was_undone(last)
            turn.prev, last.prev = last, (last.prev if last.prev is not None and now - last.prev.at <= WINDOW_S else None)
        from ..undo import is_undo_request

        bare = turn.heard.strip(" .!?")
        offer = self._offers.pop(session, None)
        if offer is not None and now - offer["at"] <= WINDOW_S and _YES.match(bare) and not turn.touchy:
            if offer.get("ids"):  # "Want me to use 18 minutes from now on?" "Yes."
                saved = self._confirm(offer["ids"])
                turn.text, turn.fixed, turn.ask = "", True, "Okay, from now on." if saved else "Okay."
                if saved:
                    await self._tell()
                return turn
            if offer.get("use") is not None and last is not None:  # "18 minutes, like for rice?" "Yes." Redo it that way
                for entry in reversed(offer.get("undo") or []):
                    if self.undo is not None:
                        await self.undo.undo(entry)
                turn.heard, turn.text, turn.applied, turn.domain = last.heard, offer["put"], [offer["use"]], last.domain
                item = next((i for i in self.lessons() if i["id"] == offer["use"]), None)
                if offer.get("matched") and item is not None:  # the yes keeps the words it matched
                    self.learn(item["domain"], offer["matched"], item["right"], item["how"], last.heard, turn.heard,
                               put=offer["put"], confirmed=True)
                self.db.execute("UPDATE memories SET uses=uses+1 WHERE id=?", (offer["use"],))
                self._write(offer["use"], used=now)
                return turn
        if offer is not None:
            self._drop_candidates(offer.get("ids") or [])  # no yes: nothing is kept, and it isn't asked again
            if _BARE_NO.match(bare):
                turn.text, turn.fixed = "", True
                return turn
        self._drop_candidates()
        if last is not None and last.maybe and (_YES.match(bare) or _BARE_NO.match(bare)):
            lesson_id, put, matched = last.maybe
            item = next((i for i in self.lessons() if i["id"] == lesson_id), None)
            if _BARE_NO.match(bare) or item is None:
                turn.text, turn.fixed = "", True  # nothing to do: the next request says what was meant
                return turn
            # a yes: the words it matched count from now on, and the request runs as meant
            self.learn(item["domain"], matched, item["right"], item["how"], last.heard, turn.heard, put=put, confirmed=True)
            self.db.execute("UPDATE memories SET uses=uses+1 WHERE id=?", (lesson_id,))
            self._write(lesson_id, used=now)
            turn.heard, turn.text, turn.applied, turn.domain = last.heard, put, [lesson_id], last.domain
            return turn
        if last is not None and (is_undo_request(turn.heard) or _BARE_NO.match(bare)):
            if _BARE_NO.match(bare):
                last.cancelled, last.at = True, now  # here, as a spoken "cancel" is answered before any reply is known
            turn.follows = last  # kept as the request to come back to
            return turn
        if last is not None and not last.touchy and not turn.touchy:
            fix = None if self._asks_else(turn.heard, last) else read_fix(turn.heard, last.heard)
            if fix is not None and (not is_command(bare) or fix.marked and (
                    _LEAD.match(bare) or self._echo(last.heard, fix, ""))):
                if await self._is_fix(last, fix) and await self._put_right(turn, last, fix):
                    return turn
            if not turn.fixed:
                turn.follows = last
        turn.text, turn.applied = await self.apply(turn.heard)
        await self._meaning(turn.heard)
        self._with_settings(turn)
        if not turn.touchy:  # a weaker match is never used unasked: the request runs as said, and it is offered after
            weak = [i for i in self._settings_for("", turn.heard, weak=True) if i["id"] not in turn.applied and i["arg"] != "items"]
            if weak:
                turn.offer = (weak[0]["id"], turn.heard.rstrip(" .!?") + " " + weak[0]["right"])
        self._requests += 1
        if not turn.applied and not turn.touchy and (picked := await self._meant(turn.heard)):
            item, put = picked
            if put:  # the model's pick, and a word of the request backs it: the code applies it, as any lesson
                turn.text, turn.applied = put, [item["id"]]
            elif self._asks * 10 < self._requests:  # the model's pick alone: offered after the normal answer, once
                self._asks += 1
                turn.word_offer = (item["id"], self._hint(item["domain"], turn.heard, item["right"]), item["right"], "")
        if not turn.applied and not turn.touchy and turn.word_offer is None and self._asks * 10 < self._requests and (
                maybe := await self._maybe(turn.heard)):
            self._asks += 1  # a weaker match: the request runs as said, and the lesson is offered after it
            turn.word_offer = (maybe[0], maybe[1], next(i["right"] for i in self.lessons() if i["id"] == maybe[0]), maybe[2])
        for lesson_id in turn.applied:
            self.db.execute("UPDATE memories SET uses=uses+1 WHERE id=?", (lesson_id,))
            self._write(lesson_id, used=now)
        if turn.applied and turn.domain == "tasks":
            rights = [i["right"] for i in self.lessons() if i["id"] in turn.applied]
            turn.text = next((t for r in rights if (t := _task_command(turn.text, r))), turn.text)
        if turn.applied:
            self._mentioned = (list(turn.applied), now)
            log.info("a lesson put %d word(s) right", len(turn.applied))
        turn.covered = not turn.touchy and bool(turn.applied or self._settings_for("", turn.heard))
        return turn

    async def _meant(self, raw: str) -> tuple[dict[str, Any], str] | None:
        """Ask the local model which lesson, if any, a request means, when no word settled it. It only picks one;
        every rule still applies here: its own part of life, nothing that names a real thing, nothing touchy.
        Returns the lesson and the request with it put in (empty when no word of the request backs the pick)."""
        if self.pick is None or sensitive(raw) or len(raw) > 300:
            return None
        where = domain(raw)
        scope = [i for i in self.lessons() if not i["whole"] and i["how"] != "heard" and (
            i["domain"] == where or where == "other" and i["domain"] in AREAS) and not self._has(raw, i["right"])]
        if not scope:
            return None
        names: list[str] = []
        for area in dict.fromkeys(i["domain"] for i in scope):
            names += list(await self._names(area))
        common = {stem(w) for n in names for w, _, _ in tokens(n)}  # "room" is in "guest room": no evidence
        mine = set(stems(raw)) - common

        def score(i: dict[str, Any]) -> int:
            return len(mine & ({stem(w) for w, _, _ in tokens(f"{i['wrong']} {i['heard']}") if not _weak(w) and w.lower() not in GENERIC}
                               - set(stems(i["right"]))))

        scope = sorted(scope, key=lambda i: (-score(i), -(i.get("uses") or 0)))[:12]
        user = ("Real names: " + ", ".join(names[:12]) + "\nLessons:\n" +
                "\n".join(f'{n}. "{i["wrong"]}" means "{i["right"]}"' for n, i in enumerate(scope, 1))
                + f'\nRequest: "{raw}"\nWhich lesson is the request about? Answer one number, 0 if none.')
        started = time.perf_counter()
        try:
            got = await self.pick(PICK_PROMPT, user)
        except Exception:  # noqa: BLE001 - no model: as before
            log.debug("lesson pick failed", exc_info=True)
            got = None
        self.pick_ms.append((time.perf_counter() - started) * 1000)
        if not got or not 1 <= got <= len(scope):
            return None
        item = scope[got - 1]
        if await self._literal(Turn(heard=raw, text=raw, domain=item["domain"])) or sensitive(item["right"]):
            return None  # the request names a real thing outright: never pointed elsewhere
        if not score(item):
            return item, ""
        keys = {stem(w) for w, _, _ in tokens(f"{item['wrong']} {item['heard']}") if not _weak(w) and w.lower() not in GENERIC} - common
        hits = [(a, b) for w, a, b in tokens(raw) if stem(w) in keys]
        stretch = raw[hits[0][0]:hits[-1][1]]
        if item["domain"] in ("house", "workouts") and len(stretch.split()) <= 3:
            put = raw[:hits[0][0]] + item["right"] + raw[hits[-1][1]:]
        else:
            put = self._hint(item["domain"], raw, item["right"])
        return item, _task_command(put, item["right"]) if item["domain"] == "tasks" else put

    async def _maybe(self, raw: str) -> tuple[int, str, str] | None:
        """A lesson this request may be about without saying its words: one of the lesson's own rarer words is here,
        in the same part of life, and the request names nothing real. Asked about, never acted on."""
        where = domain(raw)
        toks = tokens(raw)
        for item in self.lessons():
            if item["whole"] or item["domain"] != where or self._has(raw, item["right"]):
                continue
            keys = {stem(w) for w, _, _ in tokens(item["wrong"]) if not _weak(w) and len(w) > 2} - set(stems(item["right"]))
            hits = [(a, b) for w, a, b in toks if stem(w) in keys]
            if not hits or await self._literal(Turn(heard=raw, text=raw, domain=where)):
                continue
            matched = raw[hits[0][0]:hits[-1][1]]
            if len(matched.split()) > 3:
                continue
            return item["id"], self._hint(where, raw, item["right"]), matched
        return None

    async def _is_fix(self, last: Turn, fix: Fix) -> bool:
        """"The porch lights", with no "no" in front, is a correction only when the last try failed, or when it says
        more about the very thing that was asked for. Otherwise it's simply the next request."""
        used = set(stems(self._used(last)))
        if fix.marked or any(set(stems(w)) & used for w in fix.wrong):
            return True
        if fix.meant and (named := await self._target(last, fix)) and not re.search(
                rf"\b{re.escape(named)}\b", self._used(last)) and _defines(last.heard, " ".join(fix.said), named):
            return True  # it says what a word of the request stands for
        if not (last.failed or last.undone) and len(" ".join(fix.said).split()) > 4:
            return False  # after a request that went through, a whole new sentence is the next request
        if any(self._as_tool(last.heard, p) for p in fix.meant):
            return True
        if _QUESTION.match(" ".join(fix.said)):
            return False  # a question of its own, unmarked: the next request
        literal = await self._literal(last)
        if not fix.meant or literal and _ONCE.search(" ".join(fix.said)):
            return False
        if await self._asks_anew(" ".join(fix.said)):
            return False  # complete in itself: the next lift, the next light
        right = await self._target(last, fix)
        heard_as = sounds_like(right, self._slot(last.heard, "", right) or "-") if right else False
        if last.asked and not heard_as:
            return False
        if right and not literal and not re.search(rf"\b{re.escape(right)}\b", self._used(last)):
            # right after it, another real thing named, and the request had named none: a correction when it is
            # about the same thing ("the floor lamp" after "the lamp"), or the request only said "the lights"
            return last.undone or _shares(last.heard, right) or bool(set(_every(last.heard)) & GENERIC)
        if right:
            return last.failed or heard_as or bool(set(stems(right)) & (set(stems(last.heard)) | used)) or bool(self._echo(last.heard, fix, right))
        return last.domain in AREAS and any(len(p.split()) <= 3 and sounds_like(p, self._slot(last.heard, "", p) or "-")
                                            for p in fix.meant)

    def _asks_else(self, text: str, last: Turn) -> bool:
        """"Why is the sky blue? One sentence." after a request about something else: a question of its own, and no
        "not that" about the last one ("a fan? the heater" and "where'd 135 come from? ..." are about the last one)."""
        asked = re.match(r"\W*([^.!?]+)\?", text)
        if not asked or not _QUESTION.match(asked[1]) or len(asked[1].split()) < 4:
            return False
        if re.search(r"\b(?:you|that)\b", asked[1], re.I) and any(map(is_command, re.split(r"[.!?]+\s+", text[asked.end():]))):
            return False  # "did you just write that down? ... switch the kitchen radio on"
        about = f"{last.heard} {self._used(last)} {last.reply}"
        return not set(stems(asked[1])) & set(stems(about)) and not set(figures(asked[1])) & set(figures(about))

    @staticmethod
    async def _asks_anew(text: str) -> bool:
        from ..integrations.voicelog import read

        return bool(_SWITCH.search(text)) or bool((read(text) or {}).get("reps"))

    async def _put_right(self, turn: Turn, last: Turn, fix: Fix) -> bool:
        turn.fixed, turn.corrects = True, last
        if self.instant_fix(turn.heard, last.heard):
            turn.follows = last  # cos/lastturn.py takes it back and does it again; the day may still be a setting
            return True
        wrong, right, fixed = await self._resolve(last, fix, turn.heard)
        fixed = say_once(fixed)
        if last.applied and not fix.once:  # a lesson got it wrong: offered from now on, replaced if the new one gets a yes
            for lesson_id in last.applied:
                self._write(lesson_id, doubt=1)
        if not fixed or sensitive(fixed, writes=_rewrites(turn.heard, last)):
            turn.follows = last  # the model works it out; what it then does may still teach
            return False
        if not fix.once:
            turn.learned = await self._keep(last, wrong, right, fixed, turn.heard)
            if turn.learned:
                turn.note = f'From now on, "{wrong or last.heard.strip(" .!")}" means "{right or fixed}".'
                self._mentioned = (list(turn.learned), turn.at)
                await self._tell()
        turn.domain = last.domain if last.domain != "other" else domain(fixed)
        wrote = [c for c in last.tools if c.get("ok") and not self.reads(str(c.get("name")))
                 and '"logged": false' not in str(c.get("result"))]
        if wrote and not last.ids and not last.undone:
            return True  # something was saved with no way back on record: the model puts that right itself
        if last.ids and not last.undone and self.undo is not None:
            if len(last.ids) > 1:
                return True
            back = await self.undo.undo(last.ids[0])
            if not back.get("undone"):
                return True
            turn.said = str(back.get("text") or "")
        if self.drop_draft is not None and last.domain == "workouts":
            self.drop_draft()
        turn.text = fixed
        # the next correction is about this request as it was first said
        turn.heard, turn.follows = last.heard, None
        return True

    async def _tell(self) -> None:
        if self.bus is not None:
            await self.bus.publish("lessons.changed", {})

    async def after(self, turn: Turn, reply: str, tools: list[dict[str, Any]] | None = None,
                    session: str = "console") -> Turn:
        """Called when the request was answered: what ran, what changed, and whether it taught something."""
        if turn.source not in PERSON_SOURCES or not turn.heard.strip():
            return turn
        turn.tools, turn.reply = list(tools or []), str(reply or "")[:300]
        turn.ids = [int(r["id"]) for r in self.db.query("SELECT id FROM undo_journal WHERE ts>=? AND status='pending' "
                                                        "AND kind!='blocked' ORDER BY id", (turn.started,))]
        from ..undo import is_undo_request

        last = turn.follows
        bare = turn.heard.strip(" .!?")
        if last is not None and is_undo_request(turn.heard):
            last.undone, last.at = True, self.store._time()
            if last.applied:
                self._doubt(last.applied)
            return turn
        if _BARE_NO.match(bare):
            return turn
        if _LIST.match(bare) or _FORGET.match(bare):
            return turn
        turn.at = self.store._time()
        turn.touchy = turn.touchy or any(_SENSITIVE_TOOL.search(str(c.get("name"))) for c in turn.tools)
        ran = [c for c in turn.tools if c.get("ok")]
        if turn.domain == "other":  # what it took the request for says what it was about
            turn.domain = next((TOOL_AREA[c["name"]] for c in turn.tools if c.get("name") in TOOL_AREA), "other")
        turn.failed = bool(turn.tools and not ran) or not turn.ids and bool(_FAILED.search(str(reply or "")[:300]))
        turn.asked = str(reply or "").rstrip().endswith("?") and not turn.ids
        turn.applied += [i for i in self.filled if i not in turn.applied]
        was = last or turn.corrects
        if was is not None and not turn.touchy and not was.touchy:
            setting = await self._from_setting(was, turn)
            kind = self._tool_for(was.heard)
            about_setting = setting or kind and any(st.read_value(turn.spoken or turn.heard, a) is not None
                                                    for a in TOOL_SETTINGS[kind])
            if setting and was.applied:  # a use put right: that lesson goes back to being offered, not used
                for item in self.lessons(kinds="all"):
                    if item["id"] in was.applied and int(item["doubt"] or 0) < 1:
                        self._write(item["id"], doubt=1)
            if about_setting:  # "no, rice takes 18 minutes" is a setting, not a new name for anything
                said = turn.spoken or turn.heard
                rows = [self.db.one("SELECT * FROM memories WHERE id=?", (i,)) for i in turn.learned]
                named = [i for i in (self._fmt(dict(r)) for r in rows if r) if i["how"] != "setting"
                         and _states(said, i.get("wrong") or "")  # unless it says so outright: "the bird is the turkey"
                         and not any(st.read_value(i["right"], a) is not None for a in TOOL_SETTINGS.get(kind, ()))]
                for lesson_id in turn.learned:
                    if lesson_id not in [i["id"] for i in named]:
                        self.store.forget(lesson_id)
                turn.learned, turn.note = [*setting, *(i["id"] for i in named if i["id"] not in setting)], ""
        if last is not None and not turn.learned and not turn.failed and not turn.touchy and not turn.applied:
            turn.learned = await self._from_repeat(last, turn)
        turn.learned += await self._from_retry(turn)
        if turn.learned:  # candidates: asked about once, kept only on a yes
            facts = [json.loads(r["evidence"] or "{}") for r in
                     (self.db.one("SELECT evidence FROM memories WHERE id=?", (i,)) for i in turn.learned) if r]
            question = facts[0].get("ask", "") if len(facts) == 1 else ""
            if len(facts) > 1 and all(f.get("use") for f in facts):  # "1 set and 5 reps for deadlift": one question
                uses = [f["use"] for f in facts]
                about = next((f["for"] for f in facts if f.get("for")), "")
                question = f"Want me to use {', '.join(uses[:-1])} and {uses[-1]}{about} from now on?"
            if not question or turn.source == "voice" and self.quiet():
                self._drop_candidates(turn.learned)  # never asked out loud in quiet hours, so nothing is kept
                turn.learned, turn.note = [], ""
            else:
                turn.note = question
                self._offers[session] = {"ids": list(turn.learned), "at": turn.at}
                self.questions += 1
        elif turn.word_offer is not None and not turn.touchy and not turn.failed and not (turn.source == "voice" and self.quiet()):
            lesson_id, put, right, matched = turn.word_offer
            turn.note = f"The {right}, like last time?" if turn.domain in ("house", "documents") else \
                f"{right[:1].upper()}{right[1:]}, like last time?"
            self._offers[session] = {"use": lesson_id, "put": put, "undo": list(turn.ids), "at": turn.at, "matched": matched}
            self.questions += 1
        elif turn.offer is not None and not turn.touchy and not (turn.source == "voice" and self.quiet()):
            item = next((i for i in self.lessons(kinds="settings") if i["id"] == turn.offer[0]), None)
            if item is not None:
                turn.note = f"Want {re.sub(r'^for ', '', item['right'])}, like last time?"
                self._offers[session] = {"use": item["id"], "put": turn.offer[1], "undo": list(turn.ids), "at": turn.at}
                self.questions += 1
        self._last[session] = turn
        if len(self._last) > 50:
            self._last.pop(next(iter(self._last)))
        return turn

    async def _from_repeat(self, last: Turn, turn: Turn) -> list[int]:
        """An undo, a cancel or a failure, then the same request said better."""
        if turn.fixed:  # "no, the other one" that the model worked out: what it used the second time
            return await self._from_calls(last, turn)
        if ONE_OFF_HINTS.search(turn.heard) and not ONE_OFF_HINTS.search(last.heard):
            return []
        bad = last.undone or last.cancelled or last.failed
        if not (last.undone or last.cancelled) and not _shares(last.heard, turn.heard):
            # a reply that sounded like a failure, then something else entirely: the next request, unless it is the
            # same kind of request with a real name the first one lacked ("the refund form" then "2025 tax return")
            if last.domain != turn.domain or last.domain not in AREAS or not (pair := await self._left_out(last, turn.heard)):
                return []
            return await self._keep(last, pair[0], pair[1], turn.heard, turn.heard)
        a, b = _turned(last.heard), _turned(turn.heard)
        if a and b and a != b or sorted(content(last.heard)) == sorted(content(turn.heard)):
            return []
        if turn.domain == "new" and last.domain not in ("new", "other"):
            return []
        asks = turn.heard.rstrip().endswith("?") or _QUESTION.match(turn.heard) and not _QUESTION.match(last.heard)
        soon = turn.at - last.at <= RESAID_S and not asks and turn.domain != "new"  # speech carries no question mark
        if bad and (pair := await self._left_out(last, turn.heard)):
            return await self._keep(last, pair[0], pair[1], turn.heard, turn.heard)
        if bad:
            fix = read_fix(turn.heard, last.heard) or Fix()
            fix.said = fix.said or [turn.heard]
            wrong, right, _ = await self._resolve(last, fix, turn.heard)
            near = set(stems(right)) & set(stems(last.heard)) or self._echo(last.heard, fix, right)
            if right and await self._known(last.domain, right) and (soon or near):
                return await self._keep(last, wrong, right, turn.heard, turn.heard)
        asked = re.sub(r"[,.;]+ not .*$", "", turn.heard, flags=re.I)  # "the radio, not the lights"
        pair = await self._align(last, asked)
        if pair[0]:
            if not bad and not last.asked and not set(content(pair[1])) > set(content(pair[0])):
                return []  # two different requests in a row
            return await self._keep(last, pair[0], pair[1], turn.heard, turn.heard, sure=bad)
        if not (last.undone or last.cancelled) and (last.domain not in AREAS or _QUESTION.match(last.heard)):
            return []  # an answer that only sounds like a failure, then another question: two requests
        if not bad or not soon or turn.domain == "other":
            return []
        return await self._keep(last, "", "", asked, turn.heard)

    async def _left_out(self, last: Turn, said: str) -> tuple[str, str] | None:
        """Said again with a real name in it: the misread words are the stretch of the first request that the second
        one left out ("the refund form, what did I claim", then "2025 tax return, what did I claim")."""
        names = [n for n in await self._names(last.domain) if _inside(_every(n), _every(said))
                 and not _inside(_every(n), _every(last.heard))]
        name = max(names, key=len, default="")
        if not name:
            return None
        again = set(stems(said))
        gone = [r for r in self._runs(last.heard) if not {stem(t[0]) for t in r} & again]
        if not gone or len(gone[0]) > MAX_PHRASE:
            return None
        return last.heard[gone[0][0][1]:gone[0][-1][2]].lower(), name

    async def _from_calls(self, last: Turn, turn: Turn) -> list[int]:
        """The same tool with one name changed: the name it used the second time is what was meant. House only, and
        only for a name the house has: a model's own words never become a lesson."""
        if last.domain != "house":
            return []
        for old in last.tools:
            for new in turn.tools:
                if old.get("name") != new.get("name") or not new.get("ok"):
                    continue
                was, now = old.get("input") or {}, new.get("input") or {}
                for key in ("room", "name"):
                    v1, v2 = (str(d.get(key) or "").replace("_", " ").lower() for d in (was, now))
                    if v1 and v2 and v1 != v2 and v2 in await self._names("house"):
                        pair = difference(last.heard, v2)
                        wrong = pair[0] if pair else self._slot(last.heard, "", v2)
                        return await self._keep(last, wrong, v2, "", turn.heard) if wrong else []
        return []

    async def _from_retry(self, turn: Turn) -> list[int]:
        """One turn where a name failed and another worked. Nobody said so, so it waits until it happens twice."""
        if turn.domain != "house" or turn.applied or turn.learned:
            return []
        bad = [c for c in turn.tools if not c.get("ok")]
        for old in bad:
            for new in (c for c in turn.tools if c.get("ok") and c.get("name") == old.get("name")):
                for key in ("room", "name"):
                    v1, v2 = (str((c.get("input") or {}).get(key) or "").replace("_", " ").lower() for c in (old, new))
                    if v1 and v2 and v1 != v2 and _span(turn.heard, content(v1)) and v2 in await self._names("house"):
                        return await self._keep(turn, v1, v2, "", turn.heard, sure=False)
        return []

    # ------------------------------------------------------------ settings: a value for one setting
    def now(self) -> datetime:
        return datetime.fromtimestamp(self.store._time())

    def learn_setting(self, tool: str, arg: str, value: Any, ident: list[str], rule: dict[str, Any], heard: str,
                      correction: str, confirmed: bool = False) -> int | None:
        """Keep "rice timers are 18 minutes" as a candidate, to be asked about. The newest for the same tool, setting
        and thing replaces the older once the person says yes."""
        writes = tool in ("set_reminder", "add_task")
        if sensitive(heard, writes) or sensitive(correction, writes) or _SENSITIVE_TOOL.search(tool) or arg not in TOOL_SETTINGS.get(tool, ()):
            return None
        if arg in ("when", "time") and isinstance(value, str) and not re.search(r"(?i)\b(?:am|pm|noon|midnight)\b|\d(?:am|pm)", value):
            told = f"{heard} {correction}".lower()  # "with breakfast, 7:30": a clock with no am or pm takes the words around it
            half = "am" if re.search(r"\b(?:morning|breakfast|wake|before work)\b", told) else \
                "pm" if re.search(r"\b(?:evening|night|dinner|supper|bedtime|tonight|after work)\b", told) else ""
            value = re.sub(r"\b(\d{1,2}(?::\d\d)?)\b(?!\s*(?:st|nd|rd|th)\b)", rf"\1{half}", value, count=1) if half else value
        say = st.phrase(arg, value)
        if arg in ("when", "repeat", "due"):  # a day or a part of the day is the value here, never a limit on it
            rule = {k: v for k, v in rule.items() if k not in ("days", "part", "hour")}
        seen: dict[str, str] = {}
        for w, _, _ in tokens(f"{heard} {correction}"):
            if stem(w) in ident:
                seen.setdefault(stem(w), w.lower())  # "deadlift", not "deadlift deadlifts"
        about = " ".join(seen.values())
        limit = {"days": lambda d: " on " + ", ".join(x.title() for x in d) if len(d) < 5 else " on weekdays",
                 "part": lambda d: f" in the {d}" if d != "after dark" else " after dark",
                 "hour": lambda d: f" {d[0]} {d[2]}", "if": lambda d: f" when it's {d}"}
        told = "".join(limit[k](v) for k, v in rule.items() if k in limit)
        text = f"{KIND_SAID.get(tool, tool)}{' for ' + about if about else ''}: {say}{told}."
        key = f"lesson:setting:{tool}:{arg}:{' '.join(sorted(ident))}"
        facts = {"how": "setting", "domain": TOOL_AREA.get(tool) or domain(heard), "wrong": f"{tool} {arg}", "right": say,
                 "tool": tool, "arg": arg, "value": value, "ident": ident, "rule": rule, "heard": heard[:200],
                 "correction": correction[:200], "used": 0, "doubt": 0, "whole": False, "cues": ident, "put": "",
                 "figures": [], "ask": f"Want me to use {re.sub(r'^for ', '', say)}{' for ' + about if about else ''}{told} from now on?",
                 "use": re.sub(r"^for ", "", say), "for": f"{' for ' + about if about else ''}{told}"}
        return self._save(text[:1].upper() + text[1:], key, facts, ["lesson", "setting"], confirmed)

    @staticmethod
    def _ident(tool: str, args: dict[str, Any] | None, heard: str) -> list[str]:
        """What the setting is for: the timer's label, the light's room, the lift. Nothing, for the tool as a whole."""
        words = " ".join(st.identity(args).values()) if args else heard
        out = {stem(w) for w, _, _ in tokens(words) if not _weak(w) and w.lower() not in GENERIC
               and not st.kind_of(tool, w) and not re.match(r"\d", w) and not st.number(w)}
        return sorted(out)[:4]

    def _settings_for(self, tool: str, text: str, args: dict[str, Any] | None = None,
                      loose: bool = False, weak: bool = False) -> list[dict[str, Any]]:
        """The setting lessons for this request: the same kind of request, the same thing, inside the stated limits,
        and the setting left open. One per setting: the one about this thing before the general one, then the newest.
        Used unasked only on that close match. ``weak`` also takes what matched by meaning and lessons put in doubt,
        which are only ever offered."""
        if not text or sensitive(text):
            return []
        now, mine = self.now(), set(stems(text)) | (set(stems(" ".join(st.identity(args).values()))) if args else set())
        best: dict[tuple[str, str], dict[str, Any]] = {}
        other = any(st.kind_of(t, text) for t in TOOL_SETTINGS)
        items = [i for i in self.lessons(kinds="settings") if (i["tool"] == tool if tool else st.kind_of(i["tool"], text)
                 or not other and len(i["ident"] or []) >= 2 and set(i["ident"]) <= mine)]  # "movie mode in the living room"
        for item in sorted(items, key=lambda i: -len(i["ident"] or [])):
            ident = set(item["ident"] or [])
            exact = set(stems(" ".join(st.identity(args).values()))) if args and st.identity(args) else None
            if int(item.get("doubt") or 0) >= 1 and not (weak or loose):
                continue  # put right or undone once after a use: offered, never used unasked
            meant = item["id"] in self.meant and (weak or loose) or loose and bool(ident)  # matched by meaning instead
            if not meant and (ident and not ident <= mine or exact is not None and ident and exact != ident) \
                    or not ident and item["tool"] not in OPEN_TOOLS:
                continue
            if not meant and ident and exact is None and _another(text, ident, f"{item['heard']} {item.get('correction', '')}"):
                continue  # "romanian deadlift", "black tea": a word in front makes it another thing
            if not (meant or weak or loose) and _added(text, f"{item['heard']} {item.get('correction', '')}"):
                continue  # more than the confirmed situation said: offered (``weak``), not used
            if not st.within(item["rule"] or {}, now, text, loose=weak) or st.stated(text, item["arg"]):
                continue  # outside the limits the person stated, or said this time: their words win
            best.setdefault((item["tool"], item["arg"]), item)
        return list(best.values())

    def fill(self, name: str, args: dict[str, Any], user_text: str) -> list[int]:
        """Called with every tool call the model makes: a learned setting the person's words left open goes in."""
        if not user_text or _SENSITIVE_TOOL.search(name) or name not in TOOL_SETTINGS:
            return []
        used = []
        for item in self._settings_for(name, user_text, args):
            arg, value = item["arg"], item["value"]
            if arg == "items":
                if not isinstance(args.get("items"), list):
                    continue
                want = st.identity({"items": value}).get("item", "")
                new = [value[0] if st.identity({"items": [x]}).get("item") == want else x for x in args["items"]]
                if new == args["items"]:
                    continue
                args["items"] = new
            elif args.get(arg) == value:
                continue
            else:
                args[arg] = value
            used.append(item["id"])
        for lesson_id in used:
            self.db.execute("UPDATE memories SET uses=uses+1 WHERE id=?", (lesson_id,))
            self._write(lesson_id, used=self.store._time())
        self.filled += used
        return used

    async def _meaning(self, text: str) -> None:
        """Setting lessons a reworded request is about, though it shares no word with them: "spuds are boiling" for
        the potatoes timer. Only what the lesson is for is matched this way; the kind of request, the person's limits
        and their own words still decide, and meaning alone never makes one up. Each way can be switched off."""
        self.meant = set()
        strict = {i["id"] for i in self._settings_for("", text)}
        cands = [i for i in self._settings_for("", text, loose=True) if i["id"] not in strict]
        if not cands or not self.meaning:
            return
        words = set(stems(text))
        sims: dict[int, float] = {}
        if "embed" in self.meaning and self.embed is not None:
            abouts = [_thing(i["heard"]) for i in cands]  # the thing alone: whole sentences of one kind all look alike
            vecs = await self.embed([f"search_query: {_thing(text)}", *(f"search_query: {a}" for a in abouts)])
            if vecs:
                q = vecs[0]
                for item, v in zip(cands, vecs[1:]):
                    sims[item["id"]] = _cosine(q, v)
        for item in cands:
            ident = set(item["ident"] or [])
            family = "families" in self.meaning and _family(ident, words, text)
            if not family and ident & words:
                continue  # some of its words and not the rest: another thing of the same kind ("black tea" to "green tea")
            close = sims.get(item["id"], 0.0) >= EMBED_MIN if "embed" in self.meaning else True
            if family or "embed" in self.meaning and "yesno" not in self.meaning and close:
                self.meant.add(item["id"])
            elif "yesno" in self.meaning and self.pick is not None and close and ("embed" not in self.meaning or sims):
                started = time.perf_counter()
                said = await (self.pick(RULE_PROMPT, rule_question(item["heard"], item["correction"], text)) if item.get("correction")
                              else self.pick(SAME_PROMPT, f"Earlier request: {item['heard']}\nNew request: {text}"))
                self.pick_ms.append((time.perf_counter() - started) * 1000)
                if said == 1:
                    self.meant.add(item["id"])

    def _with_settings(self, turn: Turn) -> None:
        """The learned value said beside the request, so the instant route and the model both take it."""
        hits = [i for i in self._settings_for("", turn.heard) if i["arg"] != "items"]
        if hits and not turn.touchy:
            said = [i["right"] for i in hits]
            when = next((i for i in hits if i["tool"] == "set_reminder" and i["arg"] == "when"), None)
            again = next((i for i in hits if i["tool"] == "set_reminder" and i["arg"] == "repeat"), None)
            if when and again:  # "every monday at 7pm", the way a repeating reminder is said
                said = [x for x in said if x not in (when["right"], again["right"])] + [_every_phrase(when["value"], again["value"])]
            turn.text = turn.text.rstrip(" .!?") + ", " + ", ".join(said)  # commas keep "living room" whole
            turn.applied += [i["id"] for i in hits]

    def _tool_for(self, heard: str) -> str:
        if st.LIFT.search(heard or "") and st.kind_of("log_set", heard):
            return "log_set"  # "log front squat at 135" is a lift, not a food
        if st.kind_of("shopping_list", heard) and not re.search(r"(?i)\b(?:task|to-?do|chore)s?\b", heard or ""):
            return "shopping_list"  # "add bananas to the list" is shopping
        return next((t for t in TOOL_SETTINGS if st.kind_of(t, heard)), "")

    @staticmethod
    def _base(last: Turn) -> tuple[Turn, Turn | None]:
        """The request a correction is about, past a bare "cancel" or "undo", and the redo in between if there was one:
        "add bananas" / "add 2 bunches of bananas" / "it's always two bunches"."""
        first = last
        while first.prev is not None and _stops(first.heard) :
            first = first.prev
        if first is last and not _stops(last.heard or "x") and first.prev is not None:
            older = first.prev
            while older.prev is not None and _stops(older.heard):
                older = older.prev
            tool = next((t for t in TOOL_SETTINGS if st.kind_of(t, last.heard)), "")
            ran = {c.get("name") for c in last.tools} & set(TOOL_SETTINGS)
            if not tool and ran and not {c.get("name") for c in older.tools} - ran and set(content(older.heard)) & set(content(last.heard)):
                tool = next(iter(ran))  # "living room, 10 percent, purple" redoing "movie mode in the living room"
                if not st.kind_of(tool, older.heard):
                    return older, last
            if older is not first and tool and st.kind_of(tool, older.heard) and not _stops(older.heard):
                return older, last  # last was the redo
        return first, None

    @staticmethod
    def _explains(redo: str, said: str) -> bool:
        """After a redo, the next words give the same value again with a reason: "in the morning the kitchen is 40"
        after "kitchen lights on, 40 percent". That is how it is, not a change of mind."""
        kind = next((t for t in TOOL_SETTINGS if st.kind_of(t, redo)), None)
        args = TOOL_SETTINGS.get(kind, ()) if kind else tuple(a for v in TOOL_SETTINGS.values() for a in v)
        return any(st.stated(said, a) and st.read_value(said, a) is not None
                   and st.read_value(said, a) == st.read_value(redo, a) for a in args)

    @staticmethod
    def _run(text: str, tool: str, other: str) -> str:
        """The longest run of thing words in ``text`` that ``other`` does not have: "good bread" in "add the good
        bread to the list" against "sourdough"."""
        theirs, best, run = set(stems(other)), "", []
        for w, a, b in [*tokens(text), ("", 10**9, 10**9)]:
            if w and not _weak(w) and w not in GENERIC and w not in TOOL_WORDS and not st.kind_of(tool, w) \
                    and stem(w) not in theirs:
                run.append((a, b))
                continue
            if run and run[-1][1] - run[0][0] > len(best):
                best = text[run[0][0]:run[-1][1]]
            run = []
        return best.strip()

    def _renamed(self, tool: str, base: Turn, said: str, old: dict[str, Any] | None, new: dict[str, Any]) -> list[int]:
        """The thing itself put right, "the good bread = sourdough", "Joe's is the pizza place": a word lesson from the
        name the person used to the name in the corrected call. Both must be words the person said."""
        was = st.identity(old or {})
        out: list[int] = []
        for k, v in st.identity(new).items():
            wrong = was.get(k) if was.get(k) and was[k] != v else (self._run(base.heard, tool, v) if not was else "")
            right = self._run(v, tool, base.heard) if not was else v
            if was and set(stems(v)) <= set(stems(base.heard)):
                continue  # "power nap" was said: the model misread it, the words need no lesson
            told, mine = set(stems(f"{base.heard} {said}")), set(stems(base.heard))
            if wrong and right and set(stems(wrong)) <= mine and set(stems(right)) <= told \
                    and set(stems(wrong)) & set(stems(said)):
                out += [i for i in [self.learn(TOOL_AREA.get(tool) or domain(base.heard), wrong, right, "meant",
                                               base.heard, said)] if i]
        return out

    async def _from_setting(self, last: Turn, turn: Turn) -> list[int]:
        """A setting put right: the corrected call says which setting and what value, or else the correction's words do.
        A value the person had said themselves the first time is a change of mind, unless they now say it is how it
        always is; "just this once" is a one-off."""
        said = turn.spoken or turn.heard
        if not correction_teaches(said) or sensitive(said, writes=_rewrites(said, last)):
            return []
        said = re.sub(r"(?<=[a-z])[.!]+\s+(?=[a-z])", " ", said, flags=re.I)  # "every. day. it's a cat"
        base, redo = self._base(last)
        if redo is not None and not _GENERAL.search(said) and not self._explains(redo.heard, said):
            base, redo = last, None  # without "always", only the turn just before counts
        general = bool(_GENERAL.search(said)) or redo is not None
        olds = [c for c in base.tools if c.get("name") in TOOL_SETTINGS]
        news = [c for c in (redo or turn).tools if c.get("ok") and c.get("name") in TOOL_SETTINGS]
        if redo is not None:
            news = news or [c for c in turn.tools if c.get("ok") and c.get("name") in TOOL_SETTINGS]
        pairs = [(o, n) for o in olds for n in news if o.get("name") == n.get("name")]
        same = bool(pairs) and self._ident(pairs[0][1]["name"], pairs[0][0].get("input"), base.heard) == \
            self._ident(pairs[0][1]["name"], pairs[0][1].get("input"), turn.heard)
        quick = not olds and bool(news) and self._tool_for(base.heard) == news[0].get("name") \
            and bool(set(self._ident(news[0]["name"], None, base.heard)) & set(stems(said)))  # answered without a call
        if not (base.undone or base.cancelled or last.undone or last.cancelled or turn.fixed or _CORRECTING.search(said)
                or redo is not None or base is not last or (same or quick) and turn.at - last.at <= RESAID_S
                or bool(pairs or news) and _UNSAID.search(said)  # "if I don't say a weight it's 185"
                or bool(pairs) and _HOW_IT_IS.search(said)):  # "black beans in the instant pot are 40"
            return []

        def keep(tool: str, arg: str, value: Any, args: dict[str, Any] | None) -> int | None:
            if st.stated(base.heard, arg) and not general:
                return None  # the person said that value first: a change of mind
            if (rule := _RULE.search(said)) and (own := st.read_value(re.split(r"[,.;!?]", said[rule.start():])[0], arg)) is not None:
                value = own  # "when I say AC it's 68": the rule's own words win over what the model ran
            return self.learn_setting(tool, arg, value, self._ident(tool, args, base.heard),
                                      st.limits(said, st.phrase(arg, value)), base.heard, said)

        out: list[int] = []
        if pairs:
            old, new = pairs[0]
            ids = " ".join(map(str, st.identity(new.get("input") or {}).values()))
            said_new = bool(ids.strip()) and set(stems(ids)) <= set(stems(base.heard))  # the model misread a name said
            named = turn.learned or self._renamed(new["name"], base, said, old.get("input"), new.get("input") or {})
            for arg, value in st.diff(old.get("input") or {}, new.get("input") or {}).items():
                # what it is for: as first asked, or by its right name when the name was put right too
                out += [i for i in [keep(new["name"], arg, value, new.get("input") if named or said_new else old.get("input"))] if i]
            out += [] if turn.learned else named
            if out:
                return out
        tool = olds[0]["name"] if olds else self._tool_for(base.heard) or self._tool_for(said) or \
            (news[0]["name"] if news and redo is not None else "")
        args = olds[0].get("input") if olds else None
        made = next((c.get("input") or {} for c in news if c.get("name") == tool), {})  # the corrected call, if one ran
        if not olds and made:
            out += [] if turn.learned else self._renamed(tool, base, said, None, made)
        unsaid = _UNSAID.search(said)
        for arg in TOOL_SETTINGS.get(tool, ()):
            if unsaid and _UNSAID_ARG.get(unsaid["what"].lower(), unsaid["what"].lower()) == arg:
                value = made.get(arg) if made.get(arg) not in (None, "") else st.read_value(said[unsaid.end():], arg)
                out += [i for i in [keep(tool, arg, value, args)] if i and value is not None]
                continue  # what goes in when it isn't said: a default, said as one
            value = made.get(arg) if made.get(arg) not in (None, "") and st.stated(said, arg) else st.read_value(said, arg)
            if redo is not None and st.stated(redo.heard, arg) and (value is None or arg == "items"):
                value = st.read_value(redo.heard, arg)  # the redo is the request itself: its value, its thing
            if value is not None:
                out += [i for i in [keep(tool, arg, value, args)] if i]
        return out

    # ------------------------------------------------------------ "what have you learned?", "forget that one"
    def spoken(self) -> str:
        items = self.lessons(kinds="all")
        if not items:
            return ("Nothing from corrections yet. When I get something wrong, tell me what you meant and I'll keep it.")
        self._mentioned = ([i["id"] for i in items], self.store._time())
        lead = "One thing" if len(items) == 1 else f"{len(items)} things"
        told = " ".join(f"{n}. {i['text']}" if len(items) > 1 else i["text"] for n, i in enumerate(items[:5], 1))
        more = f" And {len(items) - 5} more on the screen." if len(items) > 5 else ""
        how = 'Say "forget that one" to drop it.' if len(items) == 1 else 'Say "forget the second one" to drop one.'
        return f"{lead} from your corrections. {told}{more} {how}"

    def _find(self, m: re.Match[str]) -> dict[str, Any] | None:
        items = {i["id"]: i for i in self.lessons(kinds="all")}
        about = m["about"] or m["about2"]
        if about:
            want = set(content(about)) or {one(w) for w, _, _ in tokens(about)}
            hits = [i for i in items.values() if want & set(content(f"{i['wrong']} {i['right']}"))]
            return hits[0] if len(hits) == 1 else None
        ids, at = self._mentioned
        if self.store._time() - at > MENTIONED_S:
            return None
        ids = [i for i in ids if i in items]
        nth = _ORDINAL.get((m["nth"] or "first").lower(), 0)
        return items[ids[nth]] if ids and -len(ids) <= nth < len(ids) else None

    async def instant(self, text: str, person: bool) -> tuple[str, str] | None:
        """The two things said about lessons themselves. None leaves the words to everything else."""
        if not person:
            return None
        bare = " ".join(str(text).split()).strip(" .!?,")
        if _LIST.match(bare):
            return self.spoken(), "lessons"
        m = _FORGET.match(bare)
        if not m:
            return None
        if m["all"]:
            items = self.lessons(kinds="all")
            for item in items:
                self.forget(item["id"])
            await self._tell()
            return f"Forgot all {len(items)}. I'll go by your words alone.", "lessons"
        item = self._find(m)
        if item is None:
            return None  # "forget that" may mean an answer or a memory: not ours
        self.forget(item["id"])
        await self._tell()
        if item["how"] == "setting":
            return f"Forgot it. {item['text'].rstrip('.')}: not any more.", "lessons"
        return f'Forgot it. "{item["wrong"]}" is just "{item["wrong"]}" again.', "lessons"


def register_correction_tools(registry: Any, corrections: Corrections) -> None:
    from ..skills.registry import Tool, obj_schema

    async def lessons(a: dict[str, Any], c: Any) -> Any:
        return {"lessons": [{"id": i["id"], "lesson": i["text"], "used": i["uses"]} for i in corrections.lessons()[:30]]}

    async def forget_lesson(a: dict[str, Any], c: Any) -> Any:
        if c.source not in PERSON_SOURCES:
            return {"forgotten": False, "note": "Only the person can drop a lesson."}
        gone = corrections.forget(int(a["id"]))
        await corrections._tell()
        return {"forgotten": gone is not None, **({"lesson": gone["text"]} if gone else {})}

    registry.register(Tool("lessons_learned", "What was learned from the user's corrections: which words meant what. Use "
                                              "for \"what have you learned from me?\".", obj_schema(), lessons,
                           category="memory"))
    registry.register(Tool("forget_lesson", "Drop one lesson by its id from lessons_learned, when the user asks.",
                           obj_schema({"id": {"type": "integer"}}, ["id"]), forget_lesson, category="memory",
                           skill_callable=False))
