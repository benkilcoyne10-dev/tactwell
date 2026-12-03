"""Talk to the user, not about them: notes that name them ("Sam's plan", "when Sam asks") as shown to them
("your plan", "when you ask").

Used where notes written for the record reach the screen or the speaker: overnight summaries, the debrief,
roadmap descriptions. Only the name itself is rewritten (never "he" or "his", which can mean someone else); a
verb right after it is put in the second person only when it's a known verb, so "Sam always" stays
"you always".
"""
from __future__ import annotations

import os
import re

_IRREGULAR = {"is": "are", "was": "were", "has": "have", "does": "do", "goes": "go", "isn't": "aren't",
              "wasn't": "weren't", "hasn't": "haven't", "doesn't": "don't", "says": "say"}
_VERBS = {
    "adds", "answers", "arrives", "asks", "buys", "checks", "chooses", "comes", "confirms", "decides", "files",
    "finds", "finishes", "flies", "gets", "gives", "hears", "keeps", "knows", "lands", "leaves", "likes", "makes",
    "misses", "moves", "needs", "opens", "pays", "picks", "plans", "prefers", "reaches", "reads", "replies", "runs",
    "sees", "sends", "sets", "signs", "sleeps", "starts", "stars", "stops", "takes", "taps", "tells", "thinks",
    "trains", "tries", "turns", "types", "uses", "walks", "wants", "watches", "wishes", "works", "fixes", "speaks",
    "talks", "drives", "wakes", "logs", "marks", "says", "owes", "travels", "returns", "sits", "lives", "loves",
    "acts", "cares", "drinks", "eats", "enjoys", "follows", "forgets", "hates", "learns", "lifts", "listens",
    "notices", "plays", "puts", "remembers", "rests", "shows", "skips", "studies", "teaches", "texts", "writes",
    "calls", "visits", "meets", "agrees", "approves", "allows", "accepts", "brings", "builds", "carries", "changes",
    "closes", "cooks", "counts", "covers", "creates", "deletes", "drops", "edits", "expects", "feels", "fills",
    "forwards", "grabs", "handles", "helps", "holds", "joins", "laughs", "leads", "looks", "means", "mentions",
    "orders", "packs", "pins", "posts", "prints", "pulls", "pushes", "records", "refuses", "rejects", "removes",
    "reviews", "saves", "scans", "searches", "shares", "shops", "snoozes", "spends", "submits", "switches",
    "tracks", "unlocks", "unpins", "updates", "waits", "wears", "wins", "worries",
}
_ADVERBS = r"always|also|often|never|usually|sometimes|still|just|only|already|really|then|now|rarely"


def _second(verb: str) -> str:
    low = verb.lower()
    if low in _IRREGULAR:
        out = _IRREGULAR[low]
    elif low.endswith("ies"):
        out = low[:-3] + "y"
    elif re.search(r"(?:ss|sh|ch|x|z)es$", low):
        out = low[:-2]
    elif low.endswith("s"):
        out = low[:-1]
    else:
        out = low
    return out


def to_you(text: str) -> str:
    """``text`` with the person named in BASIL_USER_NAME addressed as "you"."""
    who = os.environ.get("BASIL_USER_NAME", "").strip()
    if not text or not who or who not in text:
        return text
    pattern = rf"\b{re.escape(who)}(?:'s|’s)?\b(?:\s+({_ADVERBS})\b)?(?:\s+([A-Za-z’']+))?"

    def swap(m: re.Match[str]) -> str:
        whole = m.group(0)
        start = m.start()
        sentence_start = start == 0 or bool(re.search(r"(?:^\W*|[.!?]\s+\W*|\n\W*)$", text[:start]))
        name = re.match(re.escape(who) + r"(?:'s|’s)?", whole).group(0)  # type: ignore[union-attr]
        rest = whole[len(name):]
        if name.endswith(("'s", "’s")):
            return ("Your" if sentence_start else "your") + rest
        lead = "You" if sentence_start else "you"
        nxt = m.group(2)
        if nxt is None or not (nxt.lower() in _IRREGULAR or nxt.lower() in _VERBS):
            return lead + rest
        cut = m.start(2) - start - len(name)
        return f"{lead}{rest[:cut]}{_second(nxt)}"

    return re.sub(pattern, swap, text)
