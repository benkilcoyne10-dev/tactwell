"""Calendar defense: mission blocks are protected; when something lands on one, Basil says so and
offers the next best slot.

A protected block is a mission or training hold from "plan my week" that the user said yes to (accepted or
confirming), or a "Hold: …" event already on the real calendar. When another timed event overlaps one in the next
seven days, that's a clash: Basil names what landed on it, how many minutes it takes, and the next free stretch
of the same length in waking hours (the same day first, then the days after) that touches no event and no other
protected block. He only offers: moving a hold is the user's call, through the usual calendar confirmation.

Plain code, no model call. A demo calendar is never read. The heads-up line reads a cached scan (refreshed in the
background at most every ten minutes), so the heads-up engine never waits on the calendar.
"""
from __future__ import annotations

import asyncio
import logging
import re
import time as _time
from datetime import datetime, timedelta
from typing import Any

from .weekend import WAKING, _clock, free_blocks

log = logging.getLogger(__name__)

DAYS = 7
CAL_TIMEOUT_S = 8.0
TTL_S = 600
PROTECTED_STATES = {"accepted", "confirming", "added", "booked"}
_HOLD = re.compile(r"^\s*hold:\s*", re.I)
_ASK = re.compile(r"^(?:basil[, ]+)?(?:calendar defen[cs]e|(?:is|are) (?:anything|something) (?:on|landing on) my "
                  r"(?:mission )?(?:blocks|holds)|(?:are|is) my (?:mission )?(?:blocks|holds) (?:safe|clear|protected)|"
                  r"(?:any|check) (?:clashes|conflicts) (?:with|on) my (?:mission )?(?:blocks|holds))\??$")


def _dt(value: Any, tz: Any) -> datetime | None:
    if not value:
        return None
    try:
        d = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if d.tzinfo is None and tz is not None:
        d = d.replace(tzinfo=tz)
    return d


def _mins(n: int) -> str:
    h, m = divmod(int(n), 60)
    if not h:
        return f"{m} min"
    return f"{h} h" if not m else f"{h} h {m:02d}"


def _day(d: datetime, now: datetime) -> str:
    if d.date() == now.date():
        return "today"
    if d.date() == (now + timedelta(days=1)).date():
        return "tomorrow"
    return d.strftime("%A")


def protected_blocks(plan: dict[str, Any] | None, events: list[dict[str, Any]], tz: Any) -> list[dict[str, Any]]:
    """The user's protected mission time: accepted plan holds plus "Hold:" events, one entry per (start, end)."""
    out: dict[tuple[str, str], dict[str, Any]] = {}
    for h in (plan or {}).get("holds") or []:
        if h.get("state") not in PROTECTED_STATES or h.get("kind") not in ("mission", "training"):
            continue
        s, f = _dt(h.get("start"), tz), _dt(h.get("end"), tz)
        if s and f and f > s:
            out[(s.isoformat(timespec="minutes"), f.isoformat(timespec="minutes"))] = {
                "title": str(h.get("title") or "Mission block"), "start": s, "end": f, "hold_id": h.get("id")}
    for e in events:
        title = str(e.get("title") or "")
        if not _HOLD.match(title) or e.get("all_day"):
            continue
        s, f = _dt(e.get("start"), tz), _dt(e.get("end"), tz)
        if s and f and f > s:
            key = (s.isoformat(timespec="minutes"), f.isoformat(timespec="minutes"))
            out.setdefault(key, {"title": _HOLD.sub("", title) or "Mission block", "start": s, "end": f, "hold_id": None})
    return sorted(out.values(), key=lambda b: b["start"])


def next_slot(block: dict[str, Any], busy: list[dict[str, Any]], now: datetime, days: int = DAYS) -> tuple[datetime, datetime] | None:
    """The first free stretch as long as ``block`` from the block's own day on (not before now), in waking hours."""
    tz = now.tzinfo
    need = block["end"] - block["start"]
    first = max(block["start"].date(), now.date())
    for i in range(days):
        d = first + timedelta(days=i)
        for s, f in sorted(free_blocks(d, busy, tz, WAKING, not_before=now if d == now.date() else None),
                           key=lambda b: b[0]):
            if f - s >= need:
                return s, s + need
    return None


class CalendarDefense:
    def __init__(self, clock: Any, google: Any = None, weekplan: Any = None) -> None:
        self.clock, self.google, self.weekplan = clock, google, weekplan
        self._last: dict[str, Any] | None = None
        self._at = 0.0
        self._task: asyncio.Task[Any] | None = None

    async def _events(self, start: datetime, end: datetime) -> list[dict[str, Any]] | None:
        g = self.google
        if g is None or getattr(g, "name", "") == "fixture":
            return None
        try:
            return list(await asyncio.wait_for(g.events(start, end), CAL_TIMEOUT_S) or [])
        except Exception:  # noqa: BLE001 - no calendar: no clash claimed
            log.debug("caldefense: calendar read failed", exc_info=True)
            return None

    def _plan(self) -> dict[str, Any] | None:
        if self.weekplan is None:
            return None
        try:
            return self.weekplan.current(self.clock.now().date())
        except Exception:  # noqa: BLE001
            return None

    async def scan(self) -> dict[str, Any]:
        now = self.clock.now()
        tz = now.tzinfo
        events = await self._events(now, now + timedelta(days=DAYS + 7))
        if events is None:
            rep = {"calendar": False, "blocks": 0, "clashes": [],
                   "say": "I can't read your real calendar right now, so I can't check your mission blocks."}
            self._keep(rep)
            return rep
        blocks = [b for b in protected_blocks(self._plan(), events, tz)
                  if b["end"] > now and b["start"] < now + timedelta(days=DAYS)]
        others = [e for e in events if not _HOLD.match(str(e.get("title") or "")) and not e.get("all_day")]
        hold_busy = [{"title": "Hold", "start": b["start"].isoformat(), "end": b["end"].isoformat()} for b in blocks]
        clashes = []
        for b in blocks:
            hits, lost = [], 0
            for e in others:
                s, f = _dt(e.get("start"), tz), _dt(e.get("end"), tz)
                if s is None or f is None:
                    continue
                lo, hi = max(s, b["start"]), min(f, b["end"])
                if hi > lo:
                    hits.append(str(e.get("title") or "an event")[:80])
                    lost = max(lost, int((hi - lo).total_seconds() // 60))
            if not hits:
                continue
            slot = next_slot(b, others + hold_busy, now)
            offer = None
            if slot:
                offer = {"start": slot[0].isoformat(), "end": slot[1].isoformat(),
                         "label": f"{_day(slot[0], now)}, {_clock(slot[0])} to {_clock(slot[1])}"}
            clashes.append({"block": b["title"], "hold_id": b["hold_id"], "start": b["start"].isoformat(),
                            "end": b["end"].isoformat(), "when": f"{_day(b['start'], now)} {_clock(b['start'])}",
                            "by": hits, "minutes_lost": lost, "offer": offer,
                            "line": self._line(b, hits, lost, offer, now)})
        rep = {"calendar": True, "blocks": len(blocks), "clashes": clashes, "say": self._say(len(blocks), clashes)}
        self._keep(rep)
        return rep

    def _keep(self, rep: dict[str, Any]) -> None:
        self._last, self._at = rep, _time.monotonic()

    @staticmethod
    def _line(b: dict[str, Any], hits: list[str], lost: int, offer: dict[str, Any] | None, now: datetime) -> str:
        what = hits[0] if len(hits) == 1 else f"{hits[0]} and {len(hits) - 1} more"
        when = f"{_day(b['start'], now)} {_clock(b['start'])}"
        line = f"\"{what}\" landed on your {b['title']} block ({when}), taking {_mins(lost)}"
        return line + (f"; the next free {_mins(int((b['end'] - b['start']).total_seconds() // 60))} is "
                       f"{offer['label']}." if offer else "; there's no free stretch that long in the next week.")

    @staticmethod
    def _say(blocks: int, clashes: list[dict[str, Any]]) -> str:
        if not blocks:
            return "No mission blocks on the calendar in the next week to protect."
        if not clashes:
            return f"Your {blocks} mission block{'s are' if blocks != 1 else ' is'} clear: nothing has landed on {'them' if blocks != 1 else 'it'}."
        lines = " ".join(c["line"] for c in clashes[:3])
        more = f" {len(clashes) - 3} more clash{'es' if len(clashes) - 3 != 1 else ''} after that." if len(clashes) > 3 else ""
        return lines + more

    # ------------------------------------------------------------------ heads-up (cached, never waits)
    def _refresh_soon(self) -> None:
        if self._task is not None and not self._task.done():
            return
        if self._last is not None and _time.monotonic() - self._at < TTL_S:
            return
        try:
            self._task = asyncio.get_running_loop().create_task(self.scan())
        except RuntimeError:  # no loop (a sync test): the next async call refreshes
            pass

    def heads_up(self, now: datetime) -> list[dict[str, Any]]:
        self._refresh_soon()
        rep = self._last
        if not rep or not rep.get("clashes"):
            return []
        out = []
        for c in rep["clashes"]:
            if (_dt(c["end"], now.tzinfo) or now) <= now:
                continue
            start = _dt(c["start"], now.tzinfo)
            out.append({"key": f"caldefense:{c['start']}:{'|'.join(c['by'])}", "kind": "conflict", "icon": "calendar",
                        "tone": "warn", "text": c["line"].rstrip("."),
                        # the morning card reads only "short", and the block can be a week out: name the day
                        "short": f"Something landed on your {c['block']} block" + (f" {_day(start, now)}" if start else ""),
                        "rank": 2, "urgent": False, "say": "Heads up: " + c["line"], "ends": c["end"]})
        return out

    async def answer(self, text: str) -> str | None:
        t = re.sub(r"\s+", " ", str(text or "").strip().lower().rstrip("!."))
        if not _ASK.match(t if t.endswith("?") else t + "?") and not _ASK.match(t):
            return None
        return (await self.scan())["say"]


def register_caldefense_tools(registry: Any, defense: CalendarDefense) -> None:
    from ..skills.registry import Tool, obj_schema

    async def show(a: dict[str, Any], c: Any) -> Any:
        return await defense.scan()

    registry.register(Tool(
        "calendar_defense", "Check the user's protected mission blocks (accepted week-plan holds and 'Hold:' events) for "
                            "anything that landed on them in the next 7 days, with the next free slot of the same "
                            "length for each. Read-only: moving a block needs the user's yes and the calendar tool.",
        obj_schema({}), show, category="info", timeout_s=15))
