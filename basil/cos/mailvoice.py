"""Reply drafts in the user's voice: how he writes, counted from his own sent mail, style only.

The stored profile is numbers and words from closed lists (his usual greeting and sign-off, length, exclamation
marks, contractions): never a sentence, a recipient or a subject, so nothing private is kept and nothing someone
else wrote can reach the model through it. Quoted replies, signatures and forwards are cut before counting. It is
added to the turn only when the user talks about writing mail, and relearned monthly. Plain rules, no model call.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from collections import Counter
from datetime import date
from statistics import median
from typing import Any

log = logging.getLogger(__name__)
KEY = "mail.voice.2"  # .2: the first profiles were counted from bodies flattened to one line
MIN_SAMPLES = 5
SAMPLE = 40
DAYS = 180
STALE_DAYS = 30
GREETINGS = ("good morning", "good afternoon", "good evening", "hello", "hey", "hi", "dear")
SIGNOFFS = ("thank you", "thanks", "best regards", "kind regards", "warm regards", "regards", "all the best", "best",
            "sincerely", "respectfully", "cheers", "talk soon", "v/r")
NAMES: tuple[str, ...] = ()  # the user's own name as they sign mail; set by the app from the user_name setting
_CUT = re.compile(r"^(?:>|On [^\n]{5,200}(?:\n[^\n]{0,100})?wrote:|-{2,}\s*(?:Original|Forwarded) [Mm]essage|-- ?$|"
                  r"_{10,}|Sent from my |Get Outlook for |From: )", re.M)
_GREET = re.compile(rf"^(?P<g>{'|'.join(GREETINGS)})\b(?P<rest>[^.?]{{0,40}})$", re.I)


def _sign_re() -> "re.Pattern[str]":
    names = rf"(?:\s+(?:{'|'.join(map(re.escape, NAMES))}))?" if NAMES else ""
    return re.compile(rf"^(?P<s>{'|'.join(SIGNOFFS)})(?:\s+(?:so much|again))?\s*[,.!]?{names}$", re.I)


_SIGN = _sign_re()


def set_own_name(name: str) -> None:
    """Teach the sign-off reader how this user signs (a first name; the full name's first word too)."""
    global NAMES, _SIGN
    parts = [p for p in re.split(r"\s+", (name or "").strip()) if len(p) > 1]
    NAMES = tuple(dict.fromkeys(parts[:1] + [" ".join(parts)] if parts else []))
    _SIGN = _sign_re()
_CONTRACTION = re.compile(r"\b(?:i|you|we|they|he|she|it|that|there|what|let|don|doesn|didn|can|won|isn|aren|wasn|"
                          r"haven|hasn|couldn|wouldn|shouldn)['’](?:s|re|ll|ve|m|d|t)\b", re.I)
_ASKS = re.compile(r"\b(draft|reply|respond|e-?mail|write (?:back|to))\b", re.I)
_LEARN = re.compile(r"^(?:learn (?:my writing style|how i write(?: (?:e-?mails?|mail))?)|"
                    r"how do i (?:usually )?write(?: my)? (?:e-?mails?|mail)|what(?:'s| is) my (?:writing|e-?mail) style)$",
                    re.I)


def own_words(body: str) -> str:
    """Only what the user typed: everything from the first quote, signature or forward marker on is dropped."""
    text = body.replace("\r\n", "\n")
    cut = _CUT.search(text)
    return (text[:cut.start()] if cut else text).strip()


def features(body: str) -> dict[str, Any] | None:
    lines = [line.strip() for line in own_words(body).split("\n") if line.strip()]
    if not lines:
        return None
    greet = _GREET.match(lines[0])
    greeting, named = "", False
    if greet:
        greeting = greet["g"].capitalize()
        named = bool(re.search(r"[A-Za-z]", greet["rest"]))
    rest = lines[1:] if greet else lines
    signoff, signed, end = "", "", len(rest)
    for i in range(len(rest) - 1, max(len(rest) - 5, -1), -1):
        found = _SIGN.match(rest[i])
        if found:
            signoff, end = found["s"].capitalize(), i
            break
    tail = " ".join(rest[end:]) if signoff else (rest[-1] if rest else "")
    name = next((n for n in NAMES if re.search(rf"(?:^|[,.!\-–—]\s*){n}\.?$", tail)), "")
    if name:
        signed = name
        if not signoff and rest and rest[-1].strip(" -–—.") == name:
            end = len(rest) - 1
    text = " ".join(rest[:end])
    words = len(text.split())
    if not words:
        return None
    return {"greeting": greeting, "named": named, "signoff": signoff, "signed": signed, "words": words,
            "exclaim": "!" in text, "contraction": bool(_CONTRACTION.search(text))}


def learn(bodies: list[str]) -> dict[str, Any] | None:
    """The usual of each feature, or None with fewer than MIN_SAMPLES messages of his own words."""
    rows = [f for f in map(features, bodies) if f]
    if len(rows) < MIN_SAMPLES:
        return None

    def usual(key: str) -> str:
        return Counter(r[key] for r in rows).most_common(1)[0][0]

    def share(key: str) -> int:
        return round(100 * sum(bool(r[key]) for r in rows) / len(rows))

    greeting = usual("greeting")
    return {"samples": len(rows), "greeting": greeting,
            "named": bool(greeting) and sum(r["named"] for r in rows if r["greeting"] == greeting) * 2
            >= sum(r["greeting"] == greeting for r in rows),
            "signoff": usual("signoff"), "signed": usual("signed"), "words": int(median(r["words"] for r in rows)),
            "exclaim_pct": share("exclaim"), "contraction_pct": share("contraction")}


def describe(p: dict[str, Any], you: bool = False) -> str:
    """The style as a clause: about him ("opens with ..."), or said to him (``you``: "open with ...")."""
    s = "" if you else "s"
    greeting = (f"open{s} with \"{p['greeting']}{' <first name>' if p['named'] else ''}\"" if p["greeting"]
                else f"usually skip{s} the greeting")
    ending = [x for x in (p["signoff"], p["signed"]) if x]
    sign = f"end{s} with \"{', '.join(ending)}\"" if ending else f"usually end{s} without a sign-off"
    exclaim = (f"rarely use{s} exclamation marks" if p["exclaim_pct"] < 20
               else f"use{s} an exclamation mark in {p['exclaim_pct']}% of messages")
    contractions = (f"write{s} with contractions" if p["contraction_pct"] >= 40
                    else f"mostly write{s} words out in full")
    return f"{greeting}, run{s} about {p['words']} words, {sign}, {exclaim} and {contractions}"


class MailVoice:
    def __init__(self, db: Any, clock: Any, google: Any = None) -> None:
        self.db = db
        self.clock = clock
        self.google = google
        self._task: asyncio.Task[Any] | None = None

    def profile(self) -> dict[str, Any] | None:
        try:
            data = json.loads(self.db.get_setting(KEY, "") or "null")
        except json.JSONDecodeError:
            return None
        return data if isinstance(data, dict) and "words" in data else None

    def _real(self) -> bool:
        return self.google is not None and getattr(self.google, "name", "") != "fixture"

    async def refresh(self) -> dict[str, Any] | None:
        """Count the style again from recent sent mail. A failed or thin read keeps the old profile."""
        if not self._real():
            return None
        try:
            mails = await self.google.emails(24 * DAYS, SAMPLE, "in:sent")
        except Exception:  # noqa: BLE001
            log.debug("mail voice: sent mail read failed", exc_info=True)
            return None
        bodies = []
        for mail in mails:
            if re.match(r"\s*fwd?:", str(mail.get("subject") or ""), re.I):
                continue
            try:
                bodies.append(await self.google.message_text(mail["id"], 4000, lines=True))
            except Exception:  # noqa: BLE001
                log.debug("mail voice: one message unreadable", exc_info=True)
        found = learn(bodies)
        if found:
            found["on"] = self.clock.now().date().isoformat()
            self.db.set_setting(KEY, json.dumps(found))
        return found

    def context_line(self, text: str) -> str:
        """For a turn about writing mail: how he writes. A missing or month-old profile is relearned behind it."""
        if not self._real() or not _ASKS.search(text):
            return ""
        p = self.profile()
        old = p is None or (self.clock.now().date() - date.fromisoformat(p["on"])).days >= STALE_DAYS
        if old and (self._task is None or self._task.done()):
            self._task = asyncio.get_running_loop().create_task(self.refresh(), name="mail-voice")
        if p is None:
            return ""
        return (f"If you write mail as the user, match how he writes (counted from {p['samples']} of his sent messages): "
                f"he {describe(p)}.")

    async def answer(self, text: str) -> str | None:
        """'Learn how I write' / 'what's my email style?': read sent mail now and say what was counted."""
        t = re.sub(r"^\s*(?:hey |ok |okay )?basil[, ]+", "", text.strip(), flags=re.I).rstrip("?.! ")
        if not _LEARN.match(t):
            return None
        if not self._real():
            return "I can't read your sent mail right now, so I have no style to go on."
        p = await self.refresh() or self.profile()
        if p is None:
            return f"I need at least {MIN_SAMPLES} sent messages in your own words to learn from, and didn't find them."
        return (f"From {p['samples']} sent messages: you {describe(p, you=True)}. Drafts I write for you will "
                "follow that.")
