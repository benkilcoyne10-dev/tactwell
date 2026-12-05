"""Find a number: "Basil, what's my AA confirmation?", "my internet account number", "the UPS tracking number".

Answered instantly, with no model call, from the user's real calendar notes (two weeks either side of today) and his
real recent email (never the fixture inbox), saying where it came from. Card numbers, passwords, PINs and
social security numbers are never read out: those questions get a plain no, and anything that looks like a
card number is dropped from every answer.
"""
from __future__ import annotations

import logging
import re
from datetime import timedelta
from typing import Any

log = logging.getLogger(__name__)

_ASK = re.compile(
    r"(?:what(?:'s| is| are)|whats|find|get|give me|tell me|read me|look up|pull up)\s+"
    r"(?:me\s+)?(?:my|the|our)?\s*(?P<subject>[\w&.' -]{0,40}?)\s*"
    r"(?P<kind>confirmation|conf|record locator|booking (?:code|reference)|order|account|tracking|reference|"
    r"case|claim|ticket|quote|policy|member(?:ship)?|reservation)"
    r"(?:\s+(?:number|code|no|num|#|id))?(?:\s+(?:for|from|with|on)\s+(?:my |the )?(?P<after>[\w&.' -]{2,40}))?\s*$",
    re.I)
_NEVER = re.compile(r"\b(password|passcode|pin|card number|credit card|debit card|ssn|social security|cvv|"
                    r"routing number|bank account)\b", re.I)

_PATTERNS: dict[str, re.Pattern[str]] = {
    "confirmation": re.compile(r"\b(?:confirmation|conf\.?|record\s+locator|booking\s+(?:code|reference)|PNR|reservation)"
                               r"(?:\s+(?:code|number|#|no\.?))?\s*(?:is|:|#)?\s*([A-Z0-9]{6})\b", re.I),
    "account": re.compile(r"\baccount(?:\s+(?:number|#|no\.?))?\s*(?:ending(?:\s+in)?|is|:|#)?\s*([A-Z0-9][A-Z0-9-]{3,19})\b", re.I),
    "order": re.compile(r"\border(?:\s+(?:number|#|no\.?))?\s*(?:is|:|#)?\s*([A-Z0-9][A-Z0-9-]{4,24})\b", re.I),
    "tracking": re.compile(r"\b(1Z[0-9A-Z]{16}|9[0-9]{21,25})\b|\btracking(?:\s+(?:number|#|no\.?))?\s*(?:is|:|#)?\s*([A-Z0-9]{8,30})\b", re.I),
    "quote": re.compile(r"\bquote(?:\s+(?:number|#|no\.?))?\s*(?:is|:|#)?\s*([A-Z0-9-]{5,20})\b", re.I),
    "reference": re.compile(r"\b(?:case|claim|ticket|reference|ref\.?|policy|member(?:ship)?)(?:\s+(?:number|#|no\.?|id))?"
                            r"\s*(?:is|:|#)?\s*([A-Z0-9][A-Z0-9-]{3,19})\b", re.I),
}
_KIND = {"conf": "confirmation", "record locator": "confirmation", "booking code": "confirmation",
         "booking reference": "confirmation", "reservation": "confirmation", "case": "reference", "claim": "reference",
         "ticket": "reference", "policy": "reference", "member": "reference", "membership": "reference"}
_WORDS = {"ending", "number", "is", "the", "code", "for", "from", "and"}  # what a sloppy match can grab instead of a value
_ALIASES = {"aa": "american airlines", "american": "american airlines", "ua": "united", "dl": "delta",
            "wn": "southwest", "frontier": "frontier", "ups": "ups", "usps": "usps", "fedex": "fedex"}


def parse_request(text: str) -> tuple[str, str] | None:
    """(kind, subject) for a number question, ("never", "") for one that's never answered, or None."""
    t = re.sub(r"\s+", " ", re.sub(r"^\s*(hey |ok |okay )?basil[, ]+", "", text.strip(), flags=re.I)).rstrip("?.! ")
    if _NEVER.search(t) and re.search(r"\b(what|find|give|tell|read|look|where)\b", t, re.I):
        return ("never", "")
    m = _ASK.match(t)
    if not m:
        return None
    kind = m.group("kind").lower()
    kind = _KIND.get(kind, kind)
    subject = (m.group("subject") or m.group("after") or "").strip(" '")
    subject = re.sub(r"'s$", "", subject).strip()
    return kind, subject


def _luhn(digits: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = int(ch)
        if i % 2:
            d = d * 2 - 9 if d * 2 > 9 else d * 2
        total += d
    return total % 10 == 0


def _looks_like_card(value: str) -> bool:
    digits = re.sub(r"\D", "", value)
    return 13 <= len(digits) <= 19 and len(digits) == len(value.replace(" ", "").replace("-", "")) and _luhn(digits)


def extract(kind: str, text: str) -> list[str]:
    pattern = _PATTERNS.get(kind)
    if pattern is None or not text:
        return []
    found: list[str] = []
    for m in pattern.finditer(text):
        value = next((g for g in m.groups() if g), "")
        if kind == "confirmation" and not re.search(r"\d", value) and not value.isupper():
            continue  # "Reservation Update", "confirmation please": a word; a letters-only code is written in capitals
        value = value.strip("-").upper() if kind in ("confirmation", "tracking") else value.strip("-")
        if not value or value.lower() in _WORDS or _looks_like_card(value):
            continue
        if kind == "confirmation" and not re.search(r"[A-Z]", value):
            continue  # six digits is an order number, not a record locator
        if kind != "confirmation" and not re.search(r"\d", value):
            continue  # "Order confirmation", "account settings": a word, not a number
        if value not in found:
            found.append(value)
    return found


def _matches(subject: str, *texts: str) -> bool:
    if not subject:
        return True
    hay = " ".join(texts).lower()
    s = subject.lower()
    return s in hay or (_ALIASES.get(s, "") and _ALIASES[s] in hay) or any(
        w in hay for w in s.split() if len(w) > 2 and w not in ("the", "my"))


def _article(phrase: str) -> str:
    """'an AA confirmation', 'a UPS tracking number', 'an order number', 'a Delta confirmation'."""
    word = phrase.split()[0] if phrase.split() else phrase
    if word.isupper() and len(word) > 1:  # said letter by letter
        return "an" if word[0] in "AEFHILMNORSX" else "a"
    return "an" if word[:1].lower() in "aeio" else "a"


def _spell(value: str) -> str:
    return ", ".join(value) if len(value) <= 8 and value.isalnum() else value


class NumberFinder:
    def __init__(self, clock: Any, google: Any = None, db: Any = None) -> None:
        self.clock = clock
        self.google = google
        self.db = db

    async def answer(self, text: str) -> str | None:
        asked = parse_request(text)
        if asked is None:
            return None
        kind, subject = asked
        if kind == "never":
            return "That's one I never read out. Card numbers, passwords and PINs stay with you."
        hits = await self.find(kind, subject)
        what = f"{subject + ' ' if subject else ''}{kind} number" if kind not in ("confirmation", "tracking") else \
            f"{subject + ' ' if subject else ''}{kind}{' number' if kind == 'tracking' else ''}"
        if not hits:
            return f"I couldn't find {_article(what)} {what} in your calendar or recent email."
        value, source = hits[0]
        said = f"Your {what} is {value}"
        if _spell(value) != value:
            said += f" ({_spell(value)})"
        said += f", from {source}."
        others = [v for v, _ in hits[1:3] if v != value]
        if others:
            said += f" I also see {' and '.join(others)}."
        return said

    async def find(self, kind: str, subject: str) -> list[tuple[str, str]]:
        hits: list[tuple[str, str]] = []
        if self.google is not None and getattr(self.google, "name", "") != "fixture":
            now = self.clock.now()
            try:
                events = await self.google.events(now - timedelta(days=7), now + timedelta(days=14))
            except Exception:  # noqa: BLE001
                log.debug("calendar lookup failed", exc_info=True)
                events = []
            from ..redact import strip_street_address

            for ev in events:
                title = strip_street_address(str(ev.get("title") or ""))  # the answer is stored in his history
                body = " ".join(str(ev.get(k) or "") for k in ("title", "description", "location"))
                if _matches(subject, body):
                    hits += [(v, f'the calendar event "{title}"') for v in extract(kind, body)]
        if self.db is not None:
            try:
                rows = self.db.query("SELECT sender, subject, snippet, summary FROM inbox_items WHERE source IN "
                                     "('google', 'gmail') ORDER BY created_at DESC LIMIT 200")
            except Exception:  # noqa: BLE001
                rows = []
            for r in rows:
                body = " ".join(str(r.get(k) or "") for k in ("subject", "snippet", "summary"))
                if _matches(subject, str(r.get("sender") or ""), body):
                    sender = re.sub(r"\s*<[^>]+>", "", str(r.get("sender") or "an email")).strip('" ') or "an email"
                    hits += [(v, f"an email from {sender}") for v in extract(kind, body)]
        seen: set[str] = set()
        return [(v, s) for v, s in hits if not (v in seen or seen.add(v))]
