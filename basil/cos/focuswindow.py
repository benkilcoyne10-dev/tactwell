"""Best focus window: today's best stretch for deep work, from the user's own history.

The hours he actually finishes plan steps and focus blocks (the last 60 days) score each part of the day; today's
free gaps of 45 minutes or more on the real calendar are where the window can go; a low readiness keeps it to an
hour. The best-scoring stretch (up to two hours) in a free gap is the window: one chip on Today ("Best focus
window: 9:50–11:30"), tap to start it, or to have it start on its own. Nothing on a day with no gap, and with a
thin history the late morning is the guess.
"""
from __future__ import annotations

import json
import logging
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any

from .weekend import WAKING, free_blocks

log = logging.getLogger(__name__)
MIN_GAP = 45
MAX_LEN = 120
LOW_READINESS = 40
STEP = 15
# when history is thin: the late morning, then the early afternoon
PRIOR = {8: 0.6, 9: 0.9, 10: 1.0, 11: 0.9, 12: 0.4, 13: 0.5, 14: 0.7, 15: 0.6, 16: 0.5, 17: 0.3, 18: 0.2, 19: 0.2, 20: 0.1}


def _clock(moment: datetime) -> str:
    return moment.strftime("%I:%M %p").lstrip("0").replace(":00 ", " ")


def hour_weights(done_at: list[datetime], blocks: list[tuple[datetime, datetime]]) -> dict[int, float]:
    """How much finished work each hour of the day has seen: a step done counts 1, a focus block its hours."""
    w: dict[int, float] = defaultdict(float)
    for t in done_at:
        w[t.hour] += 1.0
    for s, e in blocks:
        t = s
        while t < e:
            nxt = min(e, (t + timedelta(hours=1)).replace(minute=0, second=0, microsecond=0))
            w[t.hour] += (nxt - t).total_seconds() / 3600
            t = nxt
    return dict(w)


def _clear_of(gaps: list[tuple[datetime, datetime]], avoid: set[int]) -> list[tuple[datetime, datetime]]:
    """The free gaps with the hours the user's own rules keep clear cut out of them."""
    out = []
    for s, f in gaps:
        t, start = s, None
        while t < f:
            ok = t.hour not in avoid
            if ok and start is None:
                start = t
            if not ok and start is not None:
                out.append((start, t))
                start = None
            t = min(f, (t + timedelta(hours=1)).replace(minute=0, second=0, microsecond=0))
        if start is not None:
            out.append((start, f))
    return out


def best_window(now: datetime, events: list[dict[str, Any]], weights: dict[int, float],
                readiness: float | None = None, prefer: set[int] | None = None,
                avoid: set[int] | None = None) -> tuple[datetime, datetime] | None:
    """prefer: hours the user said he's at his best (a lift, about as much as his busiest hour); avoid: hours his own
    rules keep clear of work (the window never touches them)."""
    tz = now.tzinfo
    gaps = free_blocks(now.date(), events, tz, WAKING, not_before=now)
    if avoid:
        gaps = _clear_of(gaps, avoid)
    gaps = [g for g in gaps if (g[1] - g[0]).total_seconds() >= MIN_GAP * 60]
    if not gaps:
        return None
    longest = 60 if readiness is not None and readiness < LOW_READINESS else MAX_LEN
    thin = sum(weights.values()) < 5
    lift = max([1.0, *weights.values()]) if prefer else 0.0
    def score_at(t: datetime) -> float:
        return (weights.get(t.hour, 0.0) + (1.0 if thin else 0.2) * PRIOR.get(t.hour, 0.0)
                + (lift if prefer and t.hour in prefer else 0.0))

    best: tuple[float, datetime, datetime] | None = None
    for s, f in sorted(gaps):
        length = timedelta(minutes=min(longest, int((f - s).total_seconds() // 60)))
        t = s
        while t + length <= f:
            score, u = 0.0, t
            while u < t + length:
                score += score_at(u)
                u += timedelta(minutes=STEP)
            if best is None or score > best[0] + 1e-9:
                best = (score, t, t + length)
            t += timedelta(minutes=STEP)
    return (best[1], best[2]) if best else None


class FocusWindow:
    def __init__(self, db: Any, clock: Any, google: Any = None, fresh: Any = None, focus: Any = None,
                 health: Any = None) -> None:
        self.db = db
        self.clock = clock
        self.google = google
        self.fresh = fresh
        self.focus = focus
        self.health = health
        self.manual: Any = None  # The user's operating manual (set in app.py): hours he's at his best, hours kept clear

    def _hints(self) -> dict[str, Any]:
        try:
            got = self.manual.hours() if self.manual is not None else None
        except Exception:  # noqa: BLE001 - the window never fails on the manual
            log.debug("focus window: manual read failed", exc_info=True)
            got = None
        return got or {"prefer": [], "avoid": [], "from": []}

    def weights(self, now: datetime) -> dict[int, float]:
        cutoff = now - timedelta(days=60)
        done: list[datetime] = []
        if self.fresh is not None and getattr(self.fresh, "available", False):
            for item in self.fresh.items():
                at = item.get("updated_at")
                if item.get("status") == "done" and at:
                    moment = datetime.fromtimestamp(float(at), tz=now.tzinfo)
                    if moment >= cutoff:
                        done.append(moment)
        blocks: list[tuple[datetime, datetime]] = []
        try:
            for r in json.loads(self.db.get_setting("focus.log", "[]") or "[]"):
                s, e = datetime.fromisoformat(r["start"]), datetime.fromisoformat(r["end"])
                if e >= cutoff and r.get("minutes", 0) >= 10:
                    blocks.append((s.astimezone(now.tzinfo), e.astimezone(now.tzinfo)))
        except (ValueError, KeyError, TypeError, json.JSONDecodeError):
            pass
        return hour_weights(done, blocks)

    def _readiness(self) -> float | None:
        if self.health is None:
            return None
        try:
            summary = self.health.summary()
            if summary.get("demo"):
                return None  # the simulator's samples never steer the user's day
            score = (summary.get("readiness") or {}).get("score")
            return float(score) if score is not None else None
        except Exception:  # noqa: BLE001
            return None

    async def today(self) -> dict[str, Any]:
        if self.google is None or getattr(self.google, "name", "") == "fixture":
            return {"window": None}
        now = self.clock.now()
        end_of_day = now.replace(hour=23, minute=59)
        try:
            events = await self.google.events(now.replace(hour=0, minute=0), end_of_day)
        except Exception:  # noqa: BLE001
            log.debug("focus window: calendar read failed", exc_info=True)
            return {"window": None}
        weights = self.weights(now)
        readiness = self._readiness()
        hints = self._hints()
        prefer, avoid = set(hints["prefer"]), set(hints["avoid"])
        found = best_window(now, events, weights, readiness, prefer, avoid)
        if found is None:
            return {"window": None}
        s, e = found
        peak = max(weights, key=weights.get) if sum(weights.values()) >= 5 else None
        if peak is None and prefer and s.hour in prefer:
            why = "when you said you're at your best"
        elif peak is None:
            why = "late morning, until your own history says otherwise"
        elif s.hour <= peak < e.hour + (1 if e.minute else 0):
            why = f"you finish the most around {_clock(now.replace(hour=peak, minute=0))}"
        else:
            why = (f"you finish the most around {_clock(now.replace(hour=peak, minute=0))}, but that's taken today; "
                   "this is the best free stretch")
        if readiness is not None and readiness < LOW_READINESS:
            why += "; an hour, since readiness is low"
        if hints["from"]:
            why += "; your manual: " + "; ".join(f"“{t}”" for t in hints["from"][:2])
        plan = self.focus.scheduled() if self.focus is not None else None
        return {"window": {"start": _clock(s), "end": _clock(e), "start_iso": s.isoformat(), "end_iso": e.isoformat(),
                           "minutes": int((e - s).total_seconds() // 60), "now": s <= now < e},
                "why": why, "scheduled": bool(plan and plan.get("start") == s.isoformat()),
                "manual": hints["from"]}
