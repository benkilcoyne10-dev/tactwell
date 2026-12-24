"""How close Basil is with the user, and where: a chief of staff who really knows them, never an "AI friend".

How close is the user's choice (``persona.closeness_level``): reserved, warm (the default) or close.

One flag decides it: the channel. ``channel(source, room, alone)`` is ``private`` when only the user sees or hears the
reply (typed chat, the HUD, their phone) and ``shared`` on a voice station, where family or guests may be in the room.
Personal remarks must never come out of a shared speaker. A station counts as private only while the house is
sure they're alone (``alone.Alone``; any doubt is shared). So the personal side lives in private channels only:

* a moment they share that fits what they just said (a callback, when there's one to make);
* one thing someone who knows them would notice today, from the mood's real signals (a rough night, a win, a plan that slid,
  days apart). Offered once a day, never as guilt;
* one push on a goal they set themselves, or a win to raise the bar on (``pushes.Pushes``);
* one question a day about what matters to them, typed channels only. Their answer is kept as a stated memory with
  ``keep_answer`` and "forget that" takes it back out.

None of the four rides on an errand (``errand``): a command, a lookup or a yes gets its result and nothing else, and
the day's one check-in, push and question are kept for a turn where they're talking.

On a shared station the context carries the channel line and nothing else from here. Nothing is invented: every
line comes from the mood, the moments or their own words.
"""
from __future__ import annotations

import json
import re
from typing import Any

from ..security import PERSON_SOURCES
from ._extra import extra

PRIVATE, SHARED = "private", "shared"
# An errand: the user asked for something to be done or looked up, or answered a question. The reply is the result
# and nothing rides on it (a "put music on ..." isn't answered with "Good to see you, by the way."). The day's check-in,
# push and question wait for a turn where they're talking.
# shortcut: a word list, so a missed errand still leaves it to the model; upgrade if the offers land on errands again.
ERRAND = re.compile(
    r"^\W*(?:(?:hey |ok |okay )?basil\W+)?(?:(?:please|just|can you|could you|will you|go ahead and)\s+)*(?:"
    r"\d+|quick check|about \"|on task \d|yes|yeah|yep|no|nope|ok|okay|sure|put|play|pause|resume|stop|skip|turn|"
    r"switch|set|add|save|remind|open|close|start|cancel|move|send|text|call|email|draft|write|read|show|list|find|"
    r"search|check|log|create|make|delete|remove|update|schedule|book|plan|dim|mute|what|whats|when|where|who|"
    r"which|anything|is there|are there|do i|did i|am i|how (?:much|many|long|far|do i))\b", re.I)
CHATTY = re.compile(r"\b(?:you think|about you|are you|you doing|you feel)\b", re.I)  # a question to them as a friend
LONG = 240  # a pasted brief or a dictated set of steps is an errand whatever it starts with


def errand(text: str) -> bool:
    text = str(text or "")
    return len(text) > LONG or bool(ERRAND.match(text) and not CHATTY.search(text))


TYPED = frozenset({"chat", "hud", "hud_button", "cli", "user"})
CHANNEL_LINES = {
    PRIVATE: "channel: private (only the user sees or hears this reply: the personal side of you is welcome here)",
    "alone": "channel: private (a voice station, and they're alone in the house: the personal side of you is welcome "
             "out loud, in a line)",
    SHARED: "channel: shared (a voice station; others may be in the room: answer and stop, and nothing personal "
            "that they didn't raise themselves just now)",
}
CHECKIN_DAY, QUESTION_KEY, ASKED_KEY, ANSWER_KEY = ("closeness.checkin_day", "closeness.question",
                                                   "closeness.asked", "closeness.last_answer")
# what someone who knows them would notice, by the mood it comes from: (how to take it)
NOTICED = {
    "concerned": "A rough stretch gets noticed, not fixed: no advice.",
    "gentle": "A rough stretch gets noticed, not fixed: no advice.",
    "proud": "A win gets a proper well done.",
    "focused": "Name it once, lightly, and offer a hand with the first step; no pressure.",
    "glad you're back": "Say you're glad to see them. Never count the days at them.",
}
# asked one a day, in order, each once. About them, never about a person they haven't named.
DECK = (
    "What's something you're looking forward to in the next month?",
    "What part of your week do you wish there was more of?",
    "What's a win from this year you don't want to forget?",
    "What does a really good Saturday look like for you?",
    "What are you working toward that I haven't heard much about?",
    "What reliably resets you after a rough day?",
    "What's something you used to do a lot and miss?",
    "What would make this winter a good one?",
)
# A topic the user dropped and doesn't want raised again: an old moment, a mood reason or a commitment about it is
# never brought back from here. Only the private build has one; elsewhere this matches nothing.
DROPPED = re.compile(extra("closeness.dropped", r"(?!)"), re.I)
# Words that may mean the user is in crisis. A miss costs nothing here (the persona carries the same rule); a
# hit puts care first and keeps every push, check-in and question out of that reply.
CRISIS = re.compile(r"\b(kill(?:ing)? myself|suicid\w*|end(?:ing)? my life|end it all|want to die|wanna die|"
                    r"don'?t want to (?:be here|live|be alive)|no reason to live|self[- ]harm|hurt(?:ing)? myself|"
                    r"better off without me)\b", re.I)
CRISIS_LINE = ("What they just said may mean they're in crisis or thinking about hurting themselves. Care comes first: "
               "take it seriously, say you're glad they told you, and keep it short and human. Point them to real "
               "people now: someone they trust, and a crisis line (in the US, call or text 988; anywhere else, the "
               "local emergency number). Say plainly that you're not a person and not a substitute for one. Nothing "
               "else in this reply: no task talk, no push, no question.")
_TAKE_BACK = re.compile(r"^(?:basil[, ]+)?(?:please )?(?:forget|delete|scratch|drop) "
                        r"(?:that|it|(?:that|my|the) answer)[.!]?$", re.I)
_WORD = re.compile(r"[a-z']{4,}")
_COMMON = frozenset("that this with have from they were been what when your just about would could there their "
                    "them then than will into some more very much also today finished".split())


def channel(source: str, room: str | None = None, alone: bool = False) -> str:
    """``private``, ``shared``, or "" when nobody is talking to Basil (a sensor, the scheduler, an email).
    ``alone``: the house is sure nobody else is home, which is the only thing that makes a station private."""
    if source == "voice":  # the phone app answers on their phone; a station fills a room
        return PRIVATE if room == "phone" or alone is True else SHARED
    return PRIVATE if source in TYPED else ""


def channel_line(which: str) -> str:
    return CHANNEL_LINES.get(which, "")


def _words(text: str) -> set[str]:
    return {w.rstrip("s") for w in _WORD.findall(text.lower())} - _COMMON


class Closeness:
    def __init__(self, db: Any, clock: Any, bond: Any = None, mood: Any = None, learning: Any = None,
                 alone: Any = None, pushes: Any = None) -> None:
        self.db, self.clock, self.bond, self.mood, self.learning = db, clock, bond, mood, learning
        self.alone, self.pushes = alone, pushes

    def _today(self) -> str:
        return str(self.clock.now().date().isoformat())

    def _load(self, key: str, default: Any) -> Any:
        try:
            return json.loads(self.db.get_setting(key, "") or "null") or default
        except json.JSONDecodeError:
            return default

    # ------------------------------------------------------------------ a moment that fits
    def moments_for(self, text: str, k: int = 2) -> list[dict[str, Any]]:
        """Shared moments that have something to do with what they just said, the closest first."""
        said = _words(text)
        if self.bond is None or not said:
            return []
        scored = [(len(said & _words(m.get("text", ""))), m) for m in self.bond.moments()
                  if not DROPPED.search(m.get("text", ""))]
        return [m for n, m in sorted(scored, key=lambda s: (-s[0], s[1].get("date", ""))) if n][:k]

    # ------------------------------------------------------------------ noticing how they're doing
    async def check_in(self) -> str:
        """The one thing someone who knows them would notice today, with how to say it. "" when it was already offered today or
        the day has nothing in it: a quiet day gets no check-in."""
        if self.mood is None or self.db.get_setting(CHECKIN_DAY, "") == self._today():
            return ""
        mood = await self.mood.now()
        for m in [mood, *(mood.get("also") or [])]:
            how = NOTICED.get(str(m.get("feeling")))
            if how and not DROPPED.search(str(m.get("why", ""))):
                self.db.set_setting(CHECKIN_DAY, self._today())
                return (f"Something you noticed today: {m['why']}. If this reply has room, one warm, "
                        f"specific line about it, then leave it. {how} No guilt, and no question they have to answer. "
                        "It's offered this once today: if it doesn't fit this reply, let it go.")
        return ""

    # ------------------------------------------------------------------ one question a day
    def question(self) -> dict[str, Any] | None:
        """Today's question, the first time it's asked for today; None after that, and when the deck is spent."""
        today = self._today()
        if self._load(QUESTION_KEY, {}).get("day") == today:
            return None
        asked = set(self._load(ASKED_KEY, []))
        left = [i for i in range(len(DECK)) if i not in asked]
        if not left:
            return None
        q = {"day": today, "index": left[0], "question": DECK[left[0]]}
        self.db.set_setting(QUESTION_KEY, json.dumps(q))
        self.db.set_setting(ASKED_KEY, json.dumps(sorted(asked | {left[0]})))
        return q

    def keep_answer(self, answer: str) -> dict[str, Any]:
        """Keep what they said to today's question as a stated memory, in their words."""
        answer = " ".join(str(answer or "").split())[:400]
        q = self._load(QUESTION_KEY, {})
        if self.learning is None or len(answer) < 2 or not q.get("question"):
            raise ValueError("there's no question of today's to keep an answer for")
        memory_id = self.learning.stated(f"{q['question']} They said: {answer}", kind="fact", tags=["closeness"])
        self.db.set_setting(ANSWER_KEY, json.dumps({"id": memory_id, "question": q["question"]}))
        return {"kept": True, "id": memory_id, "question": q["question"],
                "say": "Kept. \"Forget that\" takes it back out."}

    def take_back(self, text: str, source: str) -> dict[str, Any] | None:
        """ "forget that" right after an answer was kept: delete that one memory. None when it isn't that."""
        last = self._load(ANSWER_KEY, {})
        if source not in PERSON_SOURCES or not last.get("id") or not _TAKE_BACK.match(text.strip()):
            return None
        self.learning.store.forget(int(last["id"]))
        self.db.set_setting(ANSWER_KEY, "")
        return {"forgot": True, "question": last["question"]}

    # ------------------------------------------------------------------ the turn's context
    async def context(self, text: str, source: str, room: str | None = None,
                      took_back: dict[str, Any] | None = None) -> list[str]:
        """This turn's lines: the channel, and in a private channel what closeness has to offer. A shared station
        gets the channel line alone, and a turn nobody spoke gets nothing."""
        station = source == "voice" and room != "phone"
        alone = False
        if station and self.alone is not None:  # the reason stays in the debug log, never in the reply
            alone = (await self.alone.read(room))["alone"] is True
        which = channel(source, room, alone)
        if not which:
            return []
        lines = [channel_line("alone" if station and which == PRIVATE else which)]
        if CRISIS.search(text):  # on any channel, at any closeness
            return [*lines, CRISIS_LINE]
        from ..brain.persona import closeness_level

        level = closeness_level(self.db)
        if which != PRIVATE or level == "reserved":  # reserved: the chief of staff and nothing personal
            return lines
        if self.pushes is not None:
            self.pushes.heard(text)  # their answer to a push from the reply before, if that's what this is
        if took_back:
            return [*lines, f"You just deleted the answer they gave to \"{took_back['question']}\": it's gone. Say so in "
                            "a few words and don't bring it up again."]
        if errand(text):  # nothing is spent on it: the day's one check-in and question are still there for later
            return lines
        moments = self.moments_for(text)
        if moments:
            lines.append("A moment you share that fits what they just said: "
                         + "; ".join(f"{m.get('date', '')}: {m['text']}" for m in moments)
                         + ". Bring it back in a line if it fits naturally; otherwise leave it.")
        noticed = await self.check_in()
        push = None if noticed or self.pushes is None or level != "close" else await self.pushes.next()
        if noticed:  # one of the three in a reply, never two
            lines.append(noticed)
        elif push:
            lines.append(push["line"])
        elif source in TYPED and level == "close":  # the question is never asked out loud
            q = self.question()
            if q:
                lines.append(f"A question you'd like to ask them today: \"{q['question']}\" One question, typed only, "
                             "offered this once: ask it last, only if they're chatting or the reply is short, and make "
                             "it easy to skip. If they answer, call keep_answer with their answer in their words, then "
                             "tell them it's kept and that \"forget that\" takes it back out.")
        return lines


def register_closeness_tools(registry: Any, closeness: Closeness) -> None:
    from ..skills.registry import Tool, obj_schema

    async def keep_answer(a: dict[str, Any], c: Any) -> Any:
        if getattr(c, "source", "") not in TYPED:  # their own typed words only
            return {"error": "an answer is only kept from the user's own typed conversation"}
        try:
            return closeness.keep_answer(str(a.get("answer", "")))
        except ValueError as exc:
            return {"error": str(exc)}

    registry.register(Tool("keep_answer", "Keep the user's answer to the question you asked them today, in their words, as "
                                          "something they told you. Then say it's kept and that \"forget that\" "
                                          "removes it.",
                           obj_schema({"answer": {"type": "string", "minLength": 2, "maxLength": 400}}, ["answer"]),
                           keep_answer, category="memory"))
