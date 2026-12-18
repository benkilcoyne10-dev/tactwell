"""Wit a small local model can carry (0.2.0): plain code picks the moment, the model gets one real fact to be dry about.

Told "be witty", a 4B model reaches for the same few lines every time (the Dec 16 comparison, evals/wit). What works is
narrower: this module decides, in plain code, whether this turn may carry a joke at all, and if so hands the model one
concrete fact from the person's own day ("third timer since lunch", "the kitchen light has been on since 6 AM"). The
model answers first and may add one short dry remark about that fact, or nothing. Every other turn says: no jokes.

Never a joke:
* with bad news, a safety matter, a failure, an open alert, or a reply that has to carry a warning;
* when the person sounds upset or in a hurry, or the turn is about their body, health, money or a mistake of theirs;
* on a shared speaker about anything personal, or when the person turned wit off.
A fact is used once (``wit.used``): no fact, and no remark, is ever repeated. Callbacks (a fact from an earlier day)
come rarely: at most one every three days, only at "full".
"""
from __future__ import annotations

import itertools
import json
import re
import time
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

USED = "wit.used"          # fact keys already joked about, with when (never again)
LAST = "wit.last"          # when the last remark was offered, and the person turns since
SAID = "wit.said"          # the last asides said, so no turn of phrase comes back
SAID_KEEP = 30
KEEP_S = 400 * 86400       # how long a used fact stays used
# how often a remark may be offered: (person turns between, seconds between)
# light (the default) stays rare so it doesn't wear thin over weeks: never more than 1 turn in 10, at most 1 in 4 hours
PACE = {"light": (10, 4 * 3600), "full": (4, 20 * 60)}
CALLBACK_GAP_S = 3 * 86400

# what a fact may never be about, by its kind or its words
OFF_LIMITS_KINDS = frozenset({"health", "body", "sleep", "weight", "money", "spending", "bill", "mistake", "medical",
                              "mood", "relationship"})
_OFF_LIMITS = re.compile(
    r"\b(?:weigh(?:t|s|ed)?|kg|lbs?|pounds?|calorie|diet|sleep|slept|tired|sick|ill|pain|hurt|injur\w*|doctor|dentist|vet|clinic|hospital|appointment|"
    r"therap\w*|medic\w*|pill|blood|heart ?rate|hrv|stress\w*|anxi\w*|depress\w*|money|spent|spend\w*|bank|balance|"
    r"bills?|debt|rent|paid|pay(?:ment)?|price|cost\w*|\$|dollars?|budget|salary|broke|forgot|forgotten|missed|mistake|"
    r"wrong|late fee|overdue|mispronounc\w*|misheard|again\?)\b", re.IGNORECASE)
# the person sounds upset or rushed
_UPSET = re.compile(
    r"\b(?:ugh|damn|dammit|shit|fuck\w*|hate|awful|terrible|horrible|worst|sad|upset|angry|mad at|frustrat\w*|annoy\w*|"
    r"stress\w*|nervous|panick\w*|dread\w*|freaking out|overwhelm\w*|anxious|scared|worried|crying|cried|rough (?:day|night|week)|bad (?:day|news)|lost my|"
    r"passed away|died|funeral|break ?up|broke up|fired|laid off|can't take|sick of|fed up|exhausted|not now|"
    r"leave me alone|shut up|stop it)\b", re.IGNORECASE)
_HURRY = re.compile(r"\b(?:quick(?:ly)?|hurry|asap|right now|fast|i'?m late|running late|in a rush|rushing|no time|"
                    r"just tell me|emergency|urgent\w*|now!)\b", re.IGNORECASE)
# a death or a loss, in what was said, what a tool returned or the fact itself
_GRIEF = re.compile(
    r"\b(?:memorial|funeral\w*|wake for|the wake|a wake|burial|buried|bury|cremat\w*|condolence\w*|sympath(?:y|ies)|"
    r"obituar\w*|eulog\w*|cemetery|grave(?:side|stone)?|mourn\w*|griev\w*|grief|bereave\w*|hospice|passed away|"
    r"passing|died|dies|dying|death|dead|deceased|late (?:mother|father|mom|dad|husband|wife)|rest in peace|rip|"
    r"lost (?:my|our|her|his) (?:mom|dad|mother|father|grand\w+|husband|wife|son|daughter|brother|sister|friend|dog|cat))\b",
    re.IGNORECASE)
# a result measured against a goal they set (a race time, a step count, a target): never the subject of a joke
_GOAL = re.compile(r"\b(?:goal|target|qualif\w*|personal best|pb|pr\b|pace|of \d[\d,]* (?:steps|books|miles|km)|"
                   r"over (?:the|my|their) (?:goal|time|target)|short of|missed (?:the|my) (?:goal|cut|target)|"
                   r"place\b|\d+(?:st|nd|rd|th) place|result)\b", re.IGNORECASE)
# their own slip: a double booking, something done twice or by accident
_SLIP = re.compile(r"\b(?:twice|double[- ]?book\w*|duplicate\w*|"
                   r"by (?:accident|mistake)|accidental\w*|oops|my bad|messed up|screwed up|which one do i cancel|"
                   r"wrong one|deleted|i forgot|clash\w*|overlap\w*|conflict\w*)\b", re.IGNORECASE)


def tender(*texts: str) -> str:
    """Why a turn is no place for a joke, from any of its texts: a loss, a goal missed or met, their own slip."""
    joined = " ".join(t or "" for t in texts)
    if _GRIEF.search(joined):
        return "it touches a death or a loss"
    if _GOAL.search(joined):
        return "it's about a goal they set"
    if _SLIP.search(joined):
        return "it's about their own slip"
    return ""


# the answer itself is bad news, a safety matter or a failure
_BAD = re.compile(
    r"\b(?:delay\w*|cancel+ed|cancel+ation|lost|missing|fail\w*|error|broke\w*|down|offline|outage|unreachable|"
    r"couldn't|could not|can't|cannot|unable|didn't|declined|denied|overdue|expired|leak\w*|smoke|fire|carbon monoxide|"
    r"(?:smoke|fire|co|security|burglar|intrusion) alarm|alarm (?:is )?(?:going off|sounding|triggered)|intru\w*|break-?in|"
    r"(?:isn't|not|stopped) (?:answering|responding)|reported low|is low|person (?:at|by|in)|doorbell|rang|unlock\w*|open(?:ed)? (?:door|garage)|garage (?:is )?open|door (?:is )?open|"
    r"motion (?:at|in|by)|someone at|stranger|storm warning|tornado|flood|warning|alert|emergency|police|ambulance|"
    r"crash\w*|accident|recall\w*|low battery|battery (?:is )?low|freez\w* pipes?|no answer|not respond\w*|"
    r"sorry|unfortunately|bad news|ran out|out of stock|rejected|bounced)\b", re.IGNORECASE)


@dataclass
class Fact:
    """One concrete thing from the person's real day. ``key`` names it for "never twice"; ``day`` is its date (ISO)
    when it comes from an earlier day (a callback)."""
    kind: str
    text: str
    key: str = ""
    day: str = ""

    def __post_init__(self) -> None:
        self.key = self.key or f"{self.kind}:{self.text.lower()}"


@dataclass
class Cue:
    allowed: bool
    why: str
    fact: Fact | None = None

    def line(self) -> str:
        """The per-turn context line for the model."""
        if self.why.startswith("they sound"):
            return ("Wit: none this turn: they sound stressed, upset or rushed. Answer plainly and kindly: nothing "
                    "light-hearted, no asides about how often things happen, no jokes or quips.")
        if not self.allowed or self.fact is None:
            return "Wit: none this turn. Answer plainly and briefly: no jokes, asides, wordplay or quips."
        when = f" (from {self.fact.day}: say it as a callback to that day)" if self.fact.day else ""
        return ("Wit: this turn may carry one short dry remark, after the answer and never instead of it, about this "
                f"real fact from their day{when}: \"{self.fact.text}\". Under 12 words, understated: say the fact "
                "plainly, not a metaphor for it. No exclamation marks, no puns, nothing about the person themselves. Use only that fact; if it doesn't fit, leave "
                "the remark out.")


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z]{4,}", (text or "").lower())}


# a question about the home's safety (locks, doors, alarms, who's outside) gets a plain answer, whatever it is
_SAFETY = re.compile(r"\b(?:lock\w*|unlock\w*|door|garage|gate|window|alarm|smoke|camera|someone|somebody|noise|"
                     r"intruder|stove|oven|gas|leak|flood|storm|safe|police)\b", re.IGNORECASE)


def mood_of(said: str) -> str:
    """'upset', 'hurry' or '' from the person's own words."""
    if _UPSET.search(said or ""):
        return "upset"
    if _HURRY.search(said or ""):
        return "hurry"
    return ""


def bad_answer(answer: str) -> bool:
    """The answer the person is about to hear is bad news, a safety matter or a failure."""
    return bool(_BAD.search(answer or ""))


_MONEY = re.compile(r"[$€£]\s?\d|\b(?:how much|invoice|receipt|refund|charged?|fees?|tax(?:es)?|owe[ds]?)\b", re.IGNORECASE)


def off_limits(text: str, kind: str = "") -> bool:
    return kind in OFF_LIMITS_KINDS or bool(_OFF_LIMITS.search(text or "") or _MONEY.search(text or ""))


def choose(said: str, answer: str = "", facts: Iterable[Fact] = (), level: str = "light", *, wrong: bool = False,
           shared: bool = False, used: dict[str, float] | None = None, turns_since: int = 99,
           since_s: float = 1e9, last_callback_s: float = 1e9, hour: int | None = None) -> Cue:
    """Whether this turn may carry a remark, and about which fact. Pure: the caller keeps the log."""
    if level not in PACE:
        return Cue(False, "wit is off")
    if wrong:
        return Cue(False, "something is wrong (an alert, a failed tool)")
    if hour is not None and (hour >= 23 or hour < 5):
        return Cue(False, "it's late at night")
    how = mood_of(said)
    if how:
        return Cue(False, f"they sound {how}")
    if bad_answer(answer):
        return Cue(False, "the answer is bad news, safety or a failure")
    if _SAFETY.search(said or ""):
        return Cue(False, "they asked about the home's safety")
    if off_limits(said) or off_limits(answer):
        return Cue(False, "the turn is about their body, health, money or a mistake")
    why = tender(said, answer)
    if why:
        return Cue(False, why)
    gap_turns, gap_s = PACE[level]
    if turns_since < gap_turns or since_s < gap_s:
        return Cue(False, "a remark came too recently")
    used = used or {}
    topic = _words(said) | _words(answer)
    pool = []
    for f in facts:
        if f.key in used or off_limits(f.text, f.kind) or tender(f.text):
            continue
        if f.day and (level != "full" or shared or last_callback_s < CALLBACK_GAP_S):
            continue  # callbacks: rare, only at full, never on a shared speaker
        if shared and f.kind in ("memory", "moment", "person", "plan"):
            continue  # a shared speaker: nothing personal
        pool.append((len(topic & _words(f.text)), 0 if f.day else 1, f))
    if not pool:
        return Cue(False, "no fresh fact to be dry about")
    overlap, _, fact = max(pool, key=lambda p: (p[0], p[1]))
    small_talk = len((said or "").split()) <= 2 or re.search(r"\b(?:morning|evening|night|hello|hi|hey|how(?:'s| is| are))\b",
                                                      said or "", re.IGNORECASE)
    if overlap == 0 and not small_talk:
        return Cue(False, "no fact connected to what they asked")
    return Cue(True, "the moment allows it", fact)


_STOP = frozenset({"the", "and", "for", "was", "are", "you", "has", "had", "not", "but", "its", "all", "out", "one",
                   "got", "now", "yes", "that", "this", "with", "from", "have", "been", "they", "their", "there", "what", "when", "about",
                   "just", "same", "than", "then", "your", "into", "over", "some", "here", "were"})


def _stems(text: str) -> set[str]:
    return {w.rstrip("s") for w in re.findall(r"[a-z]{3,}", (text or "").lower())} - _STOP


# The remark is made apart from the answer (Dec 17): the answer is written with wit off, so it is as complete as any
# plain turn, and a second short call that sees only the fact writes one aside to go after it. One that fails its
# check is dropped: a plain answer is never worse than a weak joke.
REMARK_SYSTEM = (
    "You write one aside for a home assistant to say after it has answered: dry, warm and understated, like a "
    "butler who has noticed something. One sentence, under 12 words. Find the gentle irony in the fact or give the "
    "thing a small personality; never read the fact out, never explain it. No question, no exclamation mark, no "
    "pun, no emoji. Nothing about the person themselves, their body, health, money or mistakes. If nothing good "
    "comes to mind, write only NONE. Add nothing the fact doesn't say. Avoid stock words: accustomed, fond, "
    "ritual, rhythm, routine, habit, pattern.\n"
    "Fact: the hallway light has been switched 7 times today\nAside: The hallway light is having a busy day.\n"
    "Fact: the 4th timer set today\nAside: The kitchen seems to be running on a schedule today.\n"
    "Fact: \"clean the gutters\" has been on the list for 40 days\nAside: The gutters have become a long-term "
    "tenant of the list.\n"
    "Fact: the Focus playlist has played every afternoon this week\nAside: Focus is turning into a lifestyle.")
_STOCK = re.compile(r"\b(?:accustom\w*|fond|ritual\w*|rhythm\w*|routine\w*|habit\w*|pattern\w*|consisten\w*|"
                    r"posture|repetition)\b", re.IGNORECASE)
REMARK_MAX_TOKENS = 40
REMARK_WAIT_S = 6.0  # past this the aside is dropped: the answer has long been said


def remark_prompt(fact: Fact) -> str:
    when = f" (from {fact.day}: it's a callback to that day)" if fact.day else ""
    return f"Fact{when}: {fact.text}\nAside:"


def _turns(text: str, fact: Fact) -> set[tuple[str, str]]:
    """Its turns of phrase: word pairs, leaving out the fact's own words."""
    base = _stems(fact.text)
    words = [w.rstrip("s") for w in re.findall(r"[a-z]+", text.lower()) if w.rstrip("s") not in base]
    return {(a, b) for a, b in itertools.pairwise(words) if len(a) + len(b) > 5}


def check_remark(line: str, fact: Fact, said: str = "", answer: str = "", before: Iterable[str] = ()) -> str:
    """The aside cleaned up, or "" when it may not be said: empty, NONE, long, a question, a number the fact doesn't
    have, off its fact, the fact read out bare, or about anything off limits."""
    text = " ".join((line or "").strip().strip('"\u201c\u201d').split())
    text = re.sub(r"^aside:\s*", "", text, flags=re.IGNORECASE)
    if not text or re.search(r"\bnone\b", text, re.IGNORECASE) or "\n" in (line or "").strip():
        return ""
    if len(re.findall(r"[.;:\u2026]\s+\S", text)) > 0:
        return ""  # one sentence: a run of fragments ("A pattern. A rhythm.") reads like a machine
    if len(text.split()) > 14 or re.search(r"[?!]|[^\x00-\u024f\u2018-\u201d\u2014\u2013\u2026]", text):
        return ""
    if set(re.findall(r"\d+", text)) - set(re.findall(r"\d+", fact.text)):
        return ""  # a number from nowhere: a made-up fact
    if any(_turns(text, fact) & _turns(old, fact) for old in before):
        return ""  # "...has become a weekly companion" again: a phrase said twice is a tic, not wit
    if _STOCK.search(text):
        return ""  # the stock phrasings a small model leans on: said every day, they stop being wit
    if off_limits(text) or tender(text) or bad_answer(text) or mood_of(text):
        return ""
    words, base = _stems(text), _stems(fact.text)
    if not words & base:
        return ""  # it wandered off the fact: nothing to stand on
    if len(words & base) >= 0.8 * len(words):
        return ""  # the fact read out, which isn't a remark
    if answer and len(words & _stems(answer)) >= 0.8 * len(words):
        return ""  # the answer said again
    return text if text[-1] in ".\u2026" else text + "."



_TAG = re.compile(r"\s*\[[a-z][a-z ,'-]{1,40}\]")  # a delivery cue for an acting voice ("[amused]")
_PLAIN_START = re.compile(r"^(?:yes|yeah|yep|no|nope|not|done|sure|ok|okay|all set|got it|it's|it is|there's|"
                          r"there are|you have|you've got)\b", re.IGNORECASE)
_DID = re.compile(r"\b(?:turned|switched|set|added|saved|started|stopped|locked|closed|dimmed|cancel+ed|"
                  r"removed|moved|noted|scheduled|reminded|on|off)\b", re.IGNORECASE)


def first_sentence(text: str) -> str:
    flat = " ".join(_TAG.sub("", text or "").split())
    return re.split(r"(?<=[.!?])\s+", flat, maxsplit=1)[0] if flat else ""


def answered(reply: str, said: str, known: str = "", fact: str = "") -> bool:
    """Whether the reply's first sentence is the plain answer (a fact, a number, yes or no, or what was done), so an
    aside may follow it. A first sentence that draws on the day's fact and on nothing asked or returned is the
    remark itself, standing where the answer should be."""
    first = first_sentence(reply)
    if not first:
        return False
    words = _stems(first)
    asked = _stems(said) | _stems(known)
    if fact and words & _stems(fact) and not words & asked and not re.search(r"\d", first):
        return False
    return bool(re.search(r"\d", first) or _PLAIN_START.match(first) or _DID.search(first) or words & asked)

class WitLog:
    """What ``choose`` needs from earlier turns, kept in the settings table: no words of the person's, only fact keys
    and times."""

    def __init__(self, db: Any, now: Any = time.time) -> None:
        self.db, self.now = db, now

    def _load(self, key: str, default: Any) -> Any:
        try:
            value = json.loads(self.db.get_setting(key, "") or "null")
        except (ValueError, TypeError):
            return default
        return value if isinstance(value, type(default)) else default

    def used(self) -> dict[str, float]:
        cut = self.now() - KEEP_S
        return {k: v for k, v in self._load(USED, {}).items() if isinstance(v, (int, float)) and v >= cut}

    def state(self) -> dict[str, float]:
        last = self._load(LAST, {})
        now = self.now()
        return {"turns_since": int(last.get("turns", 99)), "since_s": now - float(last.get("at", 0) or 0),
                "last_callback_s": now - float(last.get("callback_at", 0) or 0)}

    def said(self) -> list[str]:
        return [x for x in self._load(SAID, []) if isinstance(x, str)]

    def aside(self, text: str) -> None:
        self.db.set_setting(SAID, json.dumps([*self.said(), text][-SAID_KEEP:]))

    def turn(self, cue: Cue) -> None:
        """One person turn passed; ``cue`` was what it was offered."""
        last = self._load(LAST, {})
        if cue.allowed and cue.fact is not None:
            used = self.used()
            used[cue.fact.key] = self.now()
            self.db.set_setting(USED, json.dumps(used))
            last = {"turns": 0, "at": self.now(),
                    "callback_at": self.now() if cue.fact.day else last.get("callback_at", 0)}
        else:
            last["turns"] = int(last.get("turns", 0)) + 1
        self.db.set_setting(LAST, json.dumps(last))


def _nth(n: int) -> str:
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def day_facts(db: Any, now: Any, personal: bool = True) -> list[Fact]:
    """Facts from this person's own records today (and, for a rare callback, the last two weeks). Counts and their own
    task titles only: never health, money or anything they got wrong. ``personal`` False (a shared speaker): counts
    only."""
    out: list[Fact] = []
    day = now.date().isoformat()
    start = now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()

    def rows(sql: str, params: tuple[Any, ...]) -> list[dict[str, Any]]:
        try:
            return db.query(sql, params)
        except Exception:  # noqa: BLE001 - a missing table on an older store: no fact from it
            return []

    timers = rows("SELECT COUNT(*) AS n FROM reminders WHERE kind='timer' AND created_at>=?", (start,))
    n = int(timers[0]["n"]) if timers else 0
    if n >= 3:
        out.append(Fact("timer", f"the {_nth(n)} timer set today", key=f"timer:{day}:{n}"))
    for r in rows("SELECT device, COUNT(*) AS n FROM actions WHERE ts>=? AND source='user' GROUP BY device "
                  "HAVING n>=5 ORDER BY n DESC LIMIT 2", (start,)):
        name = str(r["device"]).replace("_", " ").replace(".", " ")
        out.append(Fact("house", f"the {name} has been switched {r['n']} times today", key=f"device:{day}:{name}"))
    done = rows("SELECT title, created_at, done_at FROM tasks WHERE state='done' AND done_at>=?",
                (start - 14 * 86400,))
    today_done = [r for r in done if float(r["done_at"] or 0) >= start]
    if len(today_done) >= 3:
        out.append(Fact("tasks", f"{len(today_done)} tasks done today", key=f"tasks:{day}"))
    if personal:
        for r in done:
            waited = (float(r["done_at"] or 0) - float(r["created_at"] or 0)) / 86400
            title = str(r["title"] or "").strip()
            if waited < 14 or not title or off_limits(title):
                continue
            when = "" if float(r["done_at"]) >= start else time.strftime("%Y-%m-%d", time.localtime(float(r["done_at"])))
            out.append(Fact("tasks", f"\"{title}\" got done after {round(waited)} days on the list", day=when,
                            key=f"waited:{title.lower()}"))
    return out
