"""Pin to Today: whatever the user long-presses (a card, a chip, a note), or "Basil, pin that" (the last thing Basil
said), stays at the top of Today until the next morning, or until he unpins it.

"The next morning" is the next 5 AM at least six hours away: pinned in the afternoon or evening, it's gone when
the new day starts; pinned after 11 PM (still "tonight" to him), it lasts through the coming day.
"""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timedelta
from typing import Any

log = logging.getLogger(__name__)
KEY = "today.pins"
MAX_PINS = 6
MORNING_HOUR = 5
MIN_HOURS = 6
REMEMBER_S = 1800  # "pin that" reaches back half an hour
_PIN_THAT = re.compile(r"^(?:(?:ok(?:ay)?|please),? )?pin (?:that|this|it)(?: (?:to|on) (?:today|the top|my today))?"
                       r"(?: for (?:me|today))?(?:,? please)?$")


def pin_until(now: datetime) -> datetime:
    """When a pin made at ``now`` lapses: the next 5 AM at least six hours away."""
    at = now.replace(hour=MORNING_HOUR, minute=0, second=0, microsecond=0)
    if at <= now:
        at += timedelta(days=1)
    if at - now < timedelta(hours=MIN_HOURS):
        at += timedelta(days=1)
    return at


def _when(until: datetime, now: datetime) -> str:
    days = (until.date() - now.date()).days
    return "tomorrow morning" if days == 1 else "the morning after tomorrow" if days == 2 else f"{until:%A} morning"


def _gist(text: str, limit: int = 240) -> str:
    """The first sentence or two of a reply, whole, up to ``limit`` characters."""
    text = " ".join(str(text or "").split())
    if len(text) <= limit:
        return text
    cut = text[:limit]
    end = max(cut.rfind(". "), cut.rfind("? "), cut.rfind("! "))
    return cut[:end + 1] if end >= 60 else cut.rsplit(" ", 1)[0] + "…"


class Pins:
    def __init__(self, db: Any, clock: Any, bus: Any = None) -> None:
        self.db = db
        self.clock = clock
        self.bus = bus
        self._shown: tuple[datetime, str] | None = None
        self._mine: set[str] = set()  # Basil's own "Pinned…" replies never count as the thing to pin

    def _load(self) -> list[dict[str, Any]]:
        try:
            data = json.loads(self.db.get_setting(KEY, "[]") or "[]")
        except json.JSONDecodeError:
            return []
        return [p for p in data if isinstance(p, dict) and p.get("id") and p.get("text")] if isinstance(data, list) else []

    def _save(self, pins: list[dict[str, Any]]) -> None:
        self.db.set_setting(KEY, json.dumps(pins))

    async def _changed(self) -> None:
        if self.bus is not None:
            await self.bus.publish("pins.changed", {"count": len(self.list())})

    def list(self) -> list[dict[str, Any]]:
        now = self.clock.now()
        pins = self._load()
        live = []
        for p in pins:
            try:
                if datetime.fromisoformat(str(p.get("until"))) > now:
                    live.append(p)
            except ValueError:
                continue
        if len(live) != len(pins):
            self._save(live)
        return live

    async def add(self, text: str, sub: str = "", tab: str = "", kind: str = "card") -> dict[str, Any]:
        text = " ".join(str(text or "").split())[:240]
        if len(text) < 2:
            raise ValueError("nothing to pin")
        now = self.clock.now()
        pin = {"id": f"p{int(now.timestamp() * 1000)}", "text": text, "sub": " ".join(str(sub or "").split())[:160],
               "tab": str(tab or "")[:40], "kind": str(kind or "card")[:20],
               "pinned_at": now.isoformat(timespec="minutes"), "until": pin_until(now).isoformat(timespec="minutes")}
        pins = [p for p in self.list() if p["text"] != text] + [pin]  # pinning it again just refreshes it
        self._save(pins[-MAX_PINS:])
        await self._changed()
        return pin

    async def remove(self, pin_id: str) -> bool:
        pins = self._load()
        kept = [p for p in pins if p.get("id") != pin_id]
        if len(kept) == len(pins):
            return False
        self._save(kept)
        await self._changed()
        return True

    def shown(self, text: str) -> None:
        """The last thing Basil said (chat or voice), for "pin that"."""
        text = str(text or "").strip()
        if text and text not in self._mine:
            self._shown = (self.clock.now(), text)

    async def answer(self, text: str) -> str | None:
        t = re.sub(r"^\s*(hey |ok |okay )?basil[, ]+", "", text.strip().lower()).rstrip("?.! ")
        if not _PIN_THAT.match(t):
            return None
        now = self.clock.now()
        if self._shown is None or (now - self._shown[0]).total_seconds() > REMEMBER_S:
            said = "There's nothing I just said to pin. Long-press a card on Today to pin it."
        else:
            pin = await self.add(_gist(self._shown[1]), kind="said", tab="Basil")
            said = f"Pinned to Today until {_when(datetime.fromisoformat(pin['until']), now)}."
        self._mine.add(said)
        return said
