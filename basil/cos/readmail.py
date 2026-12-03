"""Read me that email: "Basil, read me the American Airlines email", "read me the latest from Dana".

The newest matching email in the user's real inbox (never the fixture), read aloud in Basil's voice: who and when,
the one-line summary, then the body with the footer, links and quoted replies cut, about a minute of it.
Saying "stop" ends it like any reply (barge-in). The HUD's Inbox has a speaker button per email for the same.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime
from email.utils import parsedate_to_datetime
from typing import Any

from .mailwatch import mentions

log = logging.getLogger(__name__)

_ASK = [
    re.compile(r"^(?:read me|read|read out|read aloud|read me out)\s+(?:the |my )?(?:latest |last |newest |new )?"
               r"(?:email|mail|message|note)\s+from\s+(?P<who>.+)$"),
    re.compile(r"^(?:read me|read|read out|read aloud)\s+(?:the |my )?(?:latest |last |newest |new )?(?:one )?from\s+(?P<who>.+)$"),
    re.compile(r"^(?:read me|read|read out|read aloud)\s+(?:the |my )?(?:latest |last |newest |new )?(?P<who>.+?)\s+"
               r"(?:email|mail|message)$"),
]
_FOOTER = re.compile(r"^\s*(unsubscribe|to unsubscribe|this (e-?mail|message) was sent|you('re| are) receiving|"
                     r"view (this email )?in (your )?browser|privacy policy|manage (your )?preferences|©|copyright|"
                     r"sent from my (iphone|android|phone)|-- ?$|on .+ wrote:$|from: .+|-----original message)", re.I)
_INLINE_FOOTER = re.compile(r"\b(contact us|privacy policy|unsubscribe|all rights reserved|this (e-?mail|message) "
                            r"was sent|please do not reply|download the [\w ]{1,20} app|view (this email )?in (your )?"
                            r"browser|manage (your )?preferences)\b|©", re.I)
MAX_CHARS = 900  # about a minute of speech
# "read my new email" names no sender: those words go to the brain, never to a search for "new"
NOT_A_SENDER = {"it", "that", "this", "them", "my", "the", "new", "last", "latest", "newest", "unread"}


def parse(text: str) -> str | None:
    t = re.sub(r"\s+", " ", re.sub(r"^\s*(hey |ok |okay )?basil[, ]+", "", text.strip().lower())).rstrip("?.! ")
    for pattern in _ASK:
        m = pattern.match(t)
        if m:
            who = re.sub(r"^(the|my)\s+", "", m.group("who").strip())
            if who and len(who) <= 50 and who not in NOT_A_SENDER:
                return who
    return None


def clean_body(text: str, limit: int = MAX_CHARS) -> str:
    """The part worth hearing: no links, no footer, no quoted thread, no blank runs."""
    keep: list[str] = []
    for line in (text or "").splitlines():
        line = line.strip()
        if _FOOTER.match(line):
            if not keep and "browser" in line.lower():
                continue  # "View this email in your browser" at the top is not the end of the mail
            break  # everything after a footer or a quoted reply is noise
        if not line or line.startswith(">"):
            continue
        line = re.sub(r"https?://\S+|www\.\S+", "", line)
        line = re.sub(r"[*_#=|]{2,}", " ", line).strip(" -•*")
        if line:
            keep.append(line)
    out = re.sub(r"\s+", " ", " ".join(keep)).strip()
    inline = _INLINE_FOOTER.search(out, 60)  # a footer run into the last paragraph ("Contact us Privacy policy ©…")
    if inline:
        out = out[:inline.start()].rstrip(" .,;:-") + "."
    out = re.sub(r"\s*\S+@\S+\.\w+", "", out)  # addresses read aloud are noise
    if len(out) > limit:
        cut = out[:limit].rsplit(". ", 1)[0]
        out = (cut if len(cut) > limit // 2 else out[:limit].rsplit(" ", 1)[0]) + ". That's the gist."
    return out


def _when(raw: str, now: datetime) -> str:
    try:
        got = parsedate_to_datetime(raw) if raw and not raw[:4].isdigit() else datetime.fromisoformat(raw)
    except (TypeError, ValueError):
        return ""
    got = got.astimezone(now.tzinfo) if got.tzinfo else got
    days = (now.date() - got.date()).days
    clock = got.strftime("%I:%M %p").lstrip("0")
    return f"today at {clock}" if days == 0 else f"yesterday at {clock}" if days == 1 else f"{got:%A}" if days < 7 else f"{got:%b} {got.day}"


class MailReader:
    def __init__(self, db: Any, clock: Any, google: Any = None) -> None:
        self.db = db
        self.clock = clock
        self.google = google

    def find(self, who: str) -> dict[str, Any] | None:
        like = f"%{who.lower()}%"
        rows = self.db.query("SELECT msg_id, sender, subject, summary, snippet, received, updated_at FROM inbox_items "
                             "WHERE source IN ('google', 'gmail') AND (LOWER(sender) LIKE ? OR LOWER(subject) LIKE ?) "
                             "ORDER BY created_at DESC", (like, like))
        for field in ("sender", "subject"):  # mail from them beats newer mail that only names them
            if hit := next((r for r in rows if mentions(who, str(r[field] or ""))), None):
                return hit
        return None

    async def read(self, item: dict[str, Any]) -> str:
        from ..relative_days import shift_relative

        sender = re.sub(r"\s*<[^>]+>", "", str(item.get("sender") or "")).strip('" ') or "Someone"
        now = self.clock.now()
        when = _when(str(item.get("received") or ""), now)
        head = f"{sender}{', ' + when if when else ''}: \"{item.get('subject') or 'no subject'}\"."
        summary = str(item.get("summary") or "").strip()
        if summary and item.get("updated_at"):  # "tomorrow's trip" written yesterday is today's
            try:
                summary = shift_relative(summary, datetime.fromtimestamp(float(item["updated_at"])).date(), now.date())
            except (TypeError, ValueError, OSError, OverflowError):
                pass
        body = ""
        if self.google is not None and getattr(self.google, "name", "") != "fixture":
            try:
                # line by line, so a quoted reply or a footer cuts there and not the whole mail
                body = clean_body(await self.google.message_text(str(item["msg_id"]), limit=6000, lines=True))
            except Exception:  # noqa: BLE001
                log.debug("reading the email body failed", exc_info=True)
        if not body:
            body = clean_body(str(item.get("snippet") or ""))
        parts = [head, summary if summary and summary.lower() not in body.lower() else ""]
        if body:
            parts.append(f"It says: {body}")
        return " ".join(p for p in parts if p)

    async def answer(self, text: str) -> str | None:
        who = parse(text)
        if who is None:
            return None
        item = self.find(who)
        if item is None:
            return f"I don't see an email from {who} in what I've read."
        return await self.read(item)
