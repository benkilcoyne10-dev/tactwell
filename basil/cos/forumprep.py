"""Forum and debate prep: practice the school board forum by voice or on the HUD.

"Basil, forum prep" (or "debate prep", "practice for the forum") starts a drill. Basil asks the questions a
candidate forum is most likely to ask *this* race, ranked from the user's own voter conversations
(``cos/voter_talks.py``): the issue raised most at the doors comes first, a rising one is flagged, and a real
voter's words ride along as the reason. The standing questions every school board forum asks (why are you running,
what qualifies you, the referendum, the superintendent) fill in after.

The user answers out loud. Basil times the answer (the HUD's stopwatch when he practices there, otherwise from the
words at a speaking pace of 150 a minute), then gives the feedback a debate coach would, all in code with no model
call: over or under the minute most forums allow, filler and hedges counted, the longest sentence to split, whether
he actually named the issue, whether he ended on a commitment, and a tightened version with the filler and hedges
cut. Every answer is saved, so "how's my forum prep?" says whether he's getting tighter.

Commands during a drill: "next" (or "skip"), "repeat", "stop". A short reply that isn't an answer (under eight
words, like "what time is it") falls through to the rest of Basil; the drill lapses after five quiet minutes.
Nothing leaves the PC.
"""
from __future__ import annotations

import re
import time
from typing import Any

from .voter_talks import _COMPILED as ISSUE_WORDS

TARGET_S = 60        # most candidate forums give a minute per answer
LONG_S = 90          # past this a moderator cuts in
SHORT_S = 20         # under this it sounds unprepared
WPM = 150            # an easy speaking pace
MIN_ANSWER_WORDS = 8
IDLE_S = 300.0

SCHEMA = """
CREATE TABLE IF NOT EXISTS forum_drills(
    id INTEGER PRIMARY KEY,
    day TEXT NOT NULL,
    question TEXT NOT NULL,
    issue TEXT NOT NULL DEFAULT '',
    answer TEXT NOT NULL,
    words INTEGER NOT NULL,
    seconds REAL NOT NULL,
    timed INTEGER NOT NULL DEFAULT 0,     -- 1 = a real stopwatch, 0 = estimated from the words
    fillers INTEGER NOT NULL DEFAULT 0,
    hedges INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
);
"""

# issue (same names as voter_talks.ISSUES) -> questions a moderator or a parent at the mic is likely to ask
BANK: dict[str, tuple[str, ...]] = {
    "class size": ("Class sizes keep growing. What would you do about it, and what would you trade to pay for it?",),
    "teachers & staff": ("How would you keep good teachers and staff in the district?",
                         "What would you say to a teacher thinking about leaving?"),
    "budget & taxes": ("The district faces hard budget choices. What would you cut first, and what would you protect?",
                       "How would you explain a tax increase, or a cut, to a family on a fixed income?"),
    "referendum": ("Would you support the next referendum? Why or why not?",),
    "facilities": ("If the district had to close or consolidate a school, how would you decide which one?",),
    "safety": ("What does a safe school look like to you, and what would you change first?",),
    "mental health": ("Students are struggling with anxiety and depression. What's the board's role?",),
    "academics": ("Reading and math scores are flat. What would you hold the district accountable for?",),
    "special education": ("How would you make sure students with IEPs and their families get what they need?",),
    "athletics & activities": ("When budgets are tight, where do athletics and activities fit?",),
    "transportation": ("Families are frustrated with busing. What can the board actually fix?",),
    "phones & screens": ("Should phones be banned during the school day? How would you enforce it?",),
    "communication": ("Parents say they feel left out of decisions. How would you change that?",),
    "early childhood": ("Should the district expand 4K and early childhood programs?",),
    "start times & calendar": ("Would you change school start times or the calendar? On what evidence?",),
}
CORE: tuple[str, ...] = (
    "Why are you running for the school board?",
    "What qualifies you for this seat?",
    "What is the biggest challenge facing the district in the next four years?",
    "How would you work with the superintendent when you disagree?",
    "Give us your closing statement: why should people vote for you?",
)

FILLERS = ("um", "uh", "erm", "like", "you know", "basically", "literally", "actually", "kind of", "sort of",
           "i mean", "so yeah", "and stuff", "or whatever")
HEDGES = ("i think", "i guess", "i feel like", "maybe", "probably", "hopefully", "i'm not sure", "i don't know",
          "just", "really")
_FILLER_RX = {w: re.compile(rf"(?<![\w']){re.escape(w)}(?![\w'])", re.I) for w in FILLERS}
_HEDGE_RX = {w: re.compile(rf"(?<![\w']){re.escape(w)}(?![\w'])", re.I) for w in HEDGES}
_COMMIT = re.compile(r"\b(?:i will|i'll|i'd push|i would push|my plan|my first|first,? i|on day one|in my first|"
                     r"i commit|i promise|i'm going to|by (?:january|february|march|april|may|june|july|august|"
                     r"september|october|november|december|next year|the end of)|\d+ ?(?:percent|%|students|days|"
                     r"months|teachers|schools|dollars))", re.I)

_START = re.compile(r"^(?:let'?s )?(?:do |start )?(?:some )?(?:forum|debate)(?: and debate)? (?:prep|practice|drill)"
                    r"|^(?:let'?s )?practice (?:for )?(?:the |a )?(?:forum|debate)|^quiz me for (?:the |a )?(?:forum|debate)"
                    r"|^(?:mock|practice) (?:forum|debate)$")
_STATS = re.compile(r"^how(?:'s| is| am i doing (?:with|on)) (?:my )?(?:forum|debate) (?:prep|practice)")
_CMDS = (("stop", re.compile(r"^(?:stop|done|i'?m done|that'?s (?:it|enough)|end|quit|cancel|finish)$")),
         ("next", re.compile(r"^(?:next|skip|pass|next question|another one|another)$")),
         ("repeat", re.compile(r"^(?:repeat|say (?:that|it) again|again|what was the question|what was that)$")))


def _norm(text: str) -> str:
    t = re.sub(r"^\s*(hey |ok |okay )?basil[, ]+", "", str(text or "").strip().lower())
    t = re.sub(r"[^\w' ]+", " ", t)
    return " ".join(re.sub(r"\b(please|thanks|thank you)\b", "", t).split())


def is_start(text: str) -> bool:
    return bool(_START.search(_norm(text)))


def _count(rx: dict[str, re.Pattern[str]], text: str) -> dict[str, int]:
    out = {w: len(p.findall(text)) for w, p in rx.items()}
    return {w: n for w, n in out.items() if n}


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", text.strip()) if s.strip()]


def tighten(text: str) -> str:
    """The answer with filler and hedges cut and the spacing and capitals fixed. Mechanical on purpose: the words
    that remain are the user's own."""
    out = text
    for w in FILLERS + HEDGES:
        word = rf"(?<![\w']){re.escape(w)}(?![\w'])"
        out = re.sub(rf",\s*{word}\s*,", " ", out, flags=re.I)  # "we should, like, fix" -> "we should fix"
        out = re.sub(rf"{word}\s*,?", "", out, flags=re.I)
    out = re.sub(r"\s+([,.!?])", r"\1", out)
    out = re.sub(r",\s*,+", ",", out)
    out = re.sub(r"([.!?])\s*,", r"\1", out)
    out = re.sub(r",\s*([.!?])", r"\1", out)
    out = re.sub(r"(^|[.!?]\s+)[,\s]+", r"\1", out)
    out = " ".join(out.split())
    out = re.sub(r"([.!?])(?=\w)", r"\1 ", out)
    out = re.sub(r"(^|[.!?]\s+)(?:so|well|okay|ok|yeah),\s*", r"\1", out, flags=re.I)  # "So, class size is…"
    return re.sub(r"(^|[.!?]\s+)([a-z])", lambda m: m.group(1) + m.group(2).upper(), out).strip(" ,")


def critique(answer: str, seconds: float | None = None, issue: str = "") -> dict[str, Any]:
    """Coach's notes on one answer. ``seconds`` is a real stopwatch reading when the HUD timed it."""
    text = " ".join(str(answer or "").split())
    words = len(re.findall(r"[\w']+", text))
    timed = seconds is not None and seconds > 0
    secs = round(float(seconds), 1) if timed else round(words / WPM * 60, 1)
    fillers, hedges = _count(_FILLER_RX, text), _count(_HEDGE_RX, text)
    sents = _sentences(text)
    longest = max(sents, key=lambda s: len(s.split()), default="")
    long_sentence = longest if len(longest.split()) > 30 else ""
    rx = ISSUE_WORDS.get(issue)
    on_topic = None if rx is None else bool(rx.search(text))
    commits = bool(_COMMIT.search(text))
    verdict = "long" if secs > LONG_S else "short" if secs < SHORT_S else "over" if secs > TARGET_S else "tight"
    tips: list[str] = []
    about = "" if timed else "about "
    if verdict == "long":
        tips.append(f"{about}{secs:.0f} seconds: a moderator cuts in at 90. Lead with your answer, then one reason.")
    elif verdict == "over":
        tips.append(f"{about}{secs:.0f} seconds: trim {secs - TARGET_S:.0f} to land inside the minute.")
    elif verdict == "short":
        tips.append(f"{about}{secs:.0f} seconds: add one concrete example from Springfield so it doesn't sound thin.")
    n_fill, n_hedge = sum(fillers.values()), sum(hedges.values())
    if n_fill >= 2:
        top = sorted(fillers.items(), key=lambda kv: -kv[1])[:2]
        tips.append(f"{n_fill} fillers ({', '.join(f'{w!r} x{n}' for w, n in top)}): pause instead.")
    if n_hedge >= 2:
        tips.append(f"{n_hedge} hedges ({', '.join(sorted(hedges)[:3])}): say it like you mean it.")
    if long_sentence:
        tips.append(f"Split the {len(long_sentence.split())}-word sentence that starts \"{' '.join(long_sentence.split()[:6])}…\".")
    if on_topic is False:
        tips.append(f"You never named {issue}: say it in your first sentence so the room knows you heard the question.")
    if not commits and words >= MIN_ANSWER_WORDS:
        tips.append("End on a commitment: what you'll do, or a number.")
    tight = tighten(text)
    return {"words": words, "seconds": secs, "timed": timed, "verdict": verdict, "fillers": fillers,
            "hedges": hedges, "long_sentence": long_sentence, "on_topic": on_topic, "commits": commits,
            "tips": tips[:4], "tighter": tight if tight and tight != text else "",
            "saved_words": max(0, words - len(re.findall(r"[\w']+", tight)))}


class ForumPrep:
    def __init__(self, db: Any, clock: Any, voter_talks: Any = None, time_fn: Any = time.monotonic,
                 busy_fn: Any = lambda: False) -> None:
        self.busy_fn = busy_fn  # true while an action waits for the user's yes
        self.db, self.clock, self.voter_talks, self._time = db, clock, voter_talks, time_fn
        self.db.conn.executescript(SCHEMA)
        self.active = False
        self.queue: list[dict[str, Any]] = []
        self.current: dict[str, Any] | None = None
        self.done = 0
        self._last = 0.0

    # ------------------------------------------------------------------ questions
    def questions(self, limit: int = 8) -> list[dict[str, Any]]:
        """Likely questions, the issues voters raise most first, then the standing ones every forum asks."""
        brief: dict[str, Any] = {}
        if self.voter_talks is not None:
            try:
                brief = self.voter_talks.brief() or {}
            except Exception:  # noqa: BLE001 - no talks just means the standing questions
                brief = {}
        total = int(brief.get("total") or 0)
        practiced = {r["question"]: r["n"] for r in self.db.query(
            "SELECT question, COUNT(*) AS n FROM forum_drills GROUP BY question")}
        out: list[dict[str, Any]] = []
        for i in brief.get("issues", []):
            qs = BANK.get(i["issue"])
            if not qs:
                continue
            q = min(qs, key=lambda x: practiced.get(x, 0))  # the one he's practiced least
            why = f"Raised in {i['count']} of {total} voter conversation{'s' if total != 1 else ''}"
            if i.get("rising"):
                why += ", and rising"
            quote = (i.get("quotes") or [{}])[0]
            out.append({"question": q, "issue": i["issue"], "why": why, "rising": bool(i.get("rising")),
                        "quote": quote.get("text", ""), "who": quote.get("who", ""), "practiced": practiced.get(q, 0)})
        for q in CORE:
            out.append({"question": q, "issue": "", "why": "Asked at nearly every school board forum", "rising": False,
                        "quote": "", "who": "", "practiced": practiced.get(q, 0)})
        return out[:limit]

    # ------------------------------------------------------------------ answers
    def record(self, question: str, answer: str, seconds: float | None = None, issue: str = "") -> dict[str, Any]:
        question = " ".join(str(question or "").split())[:300]
        answer = " ".join(str(answer or "").split())[:4000]
        if not question:
            raise ValueError("which question?")
        if len(re.findall(r"[\w']+", answer)) < 3:
            raise ValueError("say a little more: that's not an answer yet")
        if issue and issue not in BANK:
            issue = ""
        if seconds is not None:
            seconds = float(seconds)
            if not 0 < seconds <= 900:
                seconds = None
        c = critique(answer, seconds, issue)
        self.db.execute(
            "INSERT INTO forum_drills(day, question, issue, answer, words, seconds, timed, fillers, hedges, created_at)"
            " VALUES(?,?,?,?,?,?,?,?,?,?)",
            (self.clock.now().date().isoformat(), question, issue, answer, c["words"], c["seconds"], int(c["timed"]),
             sum(c["fillers"].values()), sum(c["hedges"].values()), time.time()))
        return {"question": question, "issue": issue, **c}

    def history(self) -> dict[str, Any]:
        rows = self.db.query("SELECT seconds, fillers, hedges, day FROM forum_drills ORDER BY id")
        n = len(rows)
        if not n:
            return {"count": 0, "line": "No practice answers yet. Say \"Basil, forum prep\" to start."}
        avg = lambda rs, k: sum(r[k] for r in rs) / len(rs)  # noqa: E731
        inside = sum(1 for r in rows if r["seconds"] <= TARGET_S)
        out = {"count": n, "days": len({r["day"] for r in rows}), "avg_seconds": round(avg(rows, "seconds")),
               "avg_fillers": round(avg(rows, "fillers"), 1), "inside_minute": inside}
        line = f"{n} practice answer{'s' if n != 1 else ''}, {inside} inside the minute, average {out['avg_seconds']} s"
        if n >= 6:  # the last five against the five before them
            last, prev = rows[-5:], rows[-10:-5] if n >= 10 else rows[:-5]
            ds, df = avg(last, "seconds") - avg(prev, "seconds"), avg(last, "fillers") - avg(prev, "fillers")
            bits = []
            if abs(ds) >= 5:
                bits.append(f"{abs(ds):.0f} s {'shorter' if ds < 0 else 'longer'}")
            if abs(df) >= 0.5:
                bits.append(f"{abs(df):.1f} {'fewer' if df < 0 else 'more'} fillers")
            if bits:
                line += f"; your last five are {' and '.join(bits)} than the ones before"
        out["line"] = line + "."
        return out

    # ------------------------------------------------------------------ voice drill
    def _ask(self, lead: str = "") -> str:
        if not self.queue:
            return self._finish(lead + "That's every question I had.")
        self.current = self.queue.pop(0)
        why = f" ({self.current['why']}.)" if self.current["issue"] else ""
        return f"{lead}{self.current['question']}{why} Go ahead; a minute is the target."

    def _finish(self, lead: str) -> str:
        self.active, self.current = False, None
        tail = f" {self.done} answer{'s' if self.done != 1 else ''} saved. {self.history()['line']}" if self.done else ""
        return (lead + tail).strip()

    def start(self) -> str:
        self.queue, self.done, self.active = self.questions(10), 0, True
        self.owner: tuple[str, str | None] | None = None  # the first conversation to start or answer it
        self._last = self._time()
        lead = "Forum prep. I'll ask, you answer out loud, I'll time it and tighten it. Say next, repeat or stop. "
        return self._ask(lead)

    @staticmethod
    def _spoken_notes(c: dict[str, Any]) -> str:
        head = {"tight": "Inside the minute.", "over": "A little over the minute.", "long": "Too long.",
                "short": "Short."}[c["verdict"]]
        secs = f"{'' if c['timed'] else 'About '}{c['seconds']:.0f} seconds. "
        # the length is already said: keep only the advice after it
        notes = " ".join(t.split(": ", 1)[1][:1].upper() + t.split(": ", 1)[1][1:] if re.match(r"^(about )?\d+ seconds:", t)
                         else t for t in c["tips"])
        return f"{secs}{head} {notes}".strip()

    def answer(self, text: str, source: str) -> str | None:
        from .hold import PERSON, conversation

        if source not in PERSON:
            return None
        t = _norm(text)
        if is_start(text):
            said = self.start()
            self.owner = conversation(source)
            return said
        if _STATS.search(t):
            return self.history()["line"]
        if not self.active:
            return None
        if self._time() - self._last > IDLE_S:
            self.active, self.current = False, None
            return None
        if self.owner and conversation(source) != self.owner:
            return None  # another screen or station is talking about something else
        self.owner = conversation(source)
        if t.startswith(("cancel", "never")) and self.busy_fn():
            return None  # a call or text is waiting for a yes: that "cancel" is for it, not the drill
        cmd = next((name for name, p in _CMDS if p.match(t)), None)
        if cmd == "stop":
            return self._finish("Done.")
        if cmd == "repeat" and self.current:
            self._last = self._time()
            return self.current["question"]
        if cmd == "next":
            self._last = self._time()
            return self._ask("Skipped. ")
        if self.current is None or len(re.findall(r"[\w']+", text)) < MIN_ANSWER_WORDS:
            return None  # not an answer: the rest of Basil handles it; the drill stays open
        out = self.record(self.current["question"], text, None, self.current["issue"])
        self.done += 1
        self._last = self._time()
        return self._ask(self._spoken_notes(out) + " Next: ")

    def snapshot(self) -> dict[str, Any]:
        return {"active": self.active, "current": self.current, "left": len(self.queue), "done": self.done}


def register_forum_tools(registry: Any, prep: ForumPrep) -> None:
    from ..skills.registry import Tool, obj_schema

    async def forum_questions(a: dict[str, Any], c: Any) -> Any:
        return {"questions": prep.questions(int(a.get("limit") or 8)), "history": prep.history()}

    async def forum_critique(a: dict[str, Any], c: Any) -> Any:
        return critique(str(a.get("answer", "")), a.get("seconds"), str(a.get("issue", "")))

    registry.register(Tool(
        "forum_questions", "Likely school board forum and debate questions for the user, ranked by what voters raised in "
        "his own conversation log (most-raised and rising first), then the standing forum questions; plus how his "
        "practice is going.", obj_schema({"limit": {"type": "integer"}}), forum_questions))
    registry.register(Tool(
        "forum_critique", "Coach's notes on a practice forum answer, in code: length against the one-minute target "
        "(150 words a minute if not timed), filler and hedges, the longest sentence, whether it named the issue, "
        "whether it ends on a commitment, and a tightened version. Doesn't save it.",
        obj_schema({"answer": {"type": "string"}, "seconds": {"type": "number"}, "issue": {"type": "string"}},
                   ["answer"]), forum_critique))
