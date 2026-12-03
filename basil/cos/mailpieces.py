"""USPS Informed Delivery: the morning "Your Daily Digest" email becomes "mail arriving today" on Today.

Once an hour from 6 AM to 6 PM Basil looks for today's digest in real Gmail, reads how many letters and
packages USPS scanned for delivery and, from the body (read locally, only the sender names kept), who sent
them: "Mail today: 3 pieces (Xcel Energy, the school district) · 1 package". It's a quiet heads-up chip,
and it only ever describes today's digest. "No mailpieces" days say nothing.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from datetime import date, datetime
from email.utils import parsedate_to_datetime
from typing import Any

log = logging.getLogger(__name__)

QUERY = 'from:(informeddelivery.usps.com OR usps.com) subject:("Daily Digest")'
KEY = "usps.digest"
_PIECES = re.compile(r"\b(\d{1,2}|no)\s+mail\s*pieces?\b", re.I)
_PACKAGES = re.compile(r"\b(\d{1,2}|no)\s+packages?\b", re.I)
_FOR_DAY = re.compile(r"\b(?:mon|tue|wed|thu|fri|sat|sun)[a-z]*,?\s+(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?", re.I)
_SENDER = re.compile(r"^\s*(?:from|sender)\s*:\s*(.{2,60}?)\s*$", re.I | re.M)
_NOISE = re.compile(r"usps|informed delivery|postal|resident|current resident", re.I)


def _count(rx: re.Pattern[str], text: str) -> int | None:
    m = rx.search(text)
    if not m:
        return None
    return 0 if m.group(1).lower() == "no" else int(m.group(1))


def _title(name: str) -> str:
    name = " ".join(name.split()).strip(" .,-")
    return name.title() if name.isupper() else name


def parse_digest(mail: dict[str, Any], body: str, today: date) -> dict[str, Any] | None:
    """Today's digest as {date, pieces, packages, senders}, or None if this mail isn't today's digest."""
    subject = str(mail.get("subject") or "")
    snippet = str(mail.get("snippet") or "")
    if "digest" not in subject.lower():
        return None
    day = None
    m = _FOR_DAY.search(subject)
    if m:
        try:
            day = date(today.year, int(m.group(1)), int(m.group(2)))
        except ValueError:
            day = None
    if day is None:
        try:
            day = parsedate_to_datetime(str(mail.get("date") or "")).date()
        except (TypeError, ValueError, IndexError):
            return None
    if day != today:
        return None
    text = f"{subject}\n{snippet}\n{body}"
    pieces = _count(_PIECES, text)
    packages = _count(_PACKAGES, text)
    senders = list(dict.fromkeys(_title(s) for s in _SENDER.findall(body or "") if not _NOISE.search(s)))[:6]
    if pieces is None and packages is None and not senders:
        return None
    if pieces is None and senders:
        pieces = len(senders)
    return {"date": today.isoformat(), "pieces": pieces or 0, "packages": packages or 0, "senders": senders}


def chip_text(d: dict[str, Any]) -> str:
    bits = []
    if d["pieces"]:
        who = f" ({', '.join(d['senders'][:3])}{' +more' if len(d['senders']) > 3 else ''})" if d["senders"] else ""
        bits.append(f"{d['pieces']} piece{'s' if d['pieces'] != 1 else ''}{who}")
    if d["packages"]:
        bits.append(f"{d['packages']} package{'s' if d['packages'] != 1 else ''}")
    return ("Mail today: " + " · ".join(bits)) if bits else ""


class InformedDelivery:
    def __init__(self, db: Any, clock: Any, google: Any = None) -> None:
        self.db = db
        self.clock = clock
        self.google = google  # real Gmail only; never the fixture inbox
        self._task: asyncio.Task[Any] | None = None

    def today(self) -> dict[str, Any] | None:
        try:
            d = json.loads(self.db.get_setting(KEY, "") or "null")
        except json.JSONDecodeError:
            return None
        if not isinstance(d, dict) or d.get("date") != self.clock.now().date().isoformat():
            return None
        return d

    async def scan(self) -> dict[str, Any] | None:
        if self.google is None:
            return None
        today = self.clock.now().date()
        mails = await self.google.emails(hours=30, limit=5, query=QUERY)
        for mail in sorted(mails, key=lambda m: str(m.get("date") or ""), reverse=True):
            if "digest" not in str(mail.get("subject") or "").lower():
                continue
            try:
                body = await self.google.message_text(str(mail.get("id") or ""))
            except Exception:  # noqa: BLE001
                log.debug("couldn't read the USPS digest body", exc_info=True)
                body = ""
            found = parse_digest(mail, body, today)
            if found is not None:
                self.db.set_setting(KEY, json.dumps(found))
                return found
        return None

    def heads_up(self) -> list[dict[str, Any]]:
        d = self.today()
        text = chip_text(d) if d else ""
        if not text:
            return []
        return [{"key": f"usps:{d['date']}", "kind": "mail", "icon": "send", "tone": "", "text": text,
                 "short": text, "rank": 6, "urgent": False}]

    def start(self, every_min: float = 60) -> None:
        async def loop() -> None:
            await asyncio.sleep(45)
            while True:
                now = self.clock.now()
                if 6 <= now.hour < 18 and self.today() is None:
                    try:
                        await self.scan()
                    except Exception:  # noqa: BLE001
                        log.exception("USPS digest scan failed")
                await asyncio.sleep(every_min * 60)

        if self.google is not None:
            self._task = asyncio.get_running_loop().create_task(loop(), name="usps-digest")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
