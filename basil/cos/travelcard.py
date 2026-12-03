"""Travel-day lock-screen card: one phone notification that updates in place through a travel day.

The next thing, always: leave for the airport by, boarding, in the air (and what's after), the connection, and
landing; then it clears itself. Same tag every time, so the phone replaces the card instead of stacking new ones.
It's silent except once, when it's time to leave for the airport (the one moment worth a sound), and never makes
a sound in quiet hours. Legs come from the real calendar only (the flight watcher's), never the demo one.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from datetime import datetime, timedelta
from typing import Any

from .weekend import TRAVEL_LEAD

log = logging.getLogger(__name__)
TAG = "travel-day"
KEY = "travelcard.last"
BOARDING = timedelta(minutes=30)  # domestic boarding starts about half an hour before departure
CONNECTION = timedelta(hours=12)  # a leg leaving within 12 hours of the last landing is the same trip
LEAVE_SOUND = timedelta(minutes=15)  # the leave-now update, within this of leave-by, is the one with a sound
LANDED_SHOWN = timedelta(minutes=45)  # after the last landing the card says so for a while, then it's gone
_DEST = re.compile(r"\bto\s+([A-Z][\w'’.-]*(?:\s+[A-Z][\w'’.-]*){0,2})")


def _clock(moment: datetime) -> str:
    return moment.strftime("%I:%M %p").lstrip("0").replace(":00 ", " ")


def _span(delta: timedelta) -> str:
    h, m = divmod(int(delta.total_seconds() // 60), 60)
    return f"{h} h {m:02d} m" if h else f"{m} min"


def destination(leg: dict[str, Any]) -> str:
    found = _DEST.findall(str(leg.get("title") or ""))
    return found[-1].replace(" O'Hare", "").replace(" O’Hare", "") if found else "your destination"


def trip(legs: list[dict[str, Any]], now: datetime) -> list[dict[str, Any]]:
    """Today's trip: the legs around now, chained while each departs within 12 hours of the last landing."""
    chains: list[list[dict[str, Any]]] = []
    for leg in sorted(legs, key=lambda l: l["dep"]):
        if chains and leg["dep"] - chains[-1][-1]["arr"] <= CONNECTION:
            chains[-1].append(leg)
        else:
            chains.append([leg])
    # landed legs stay in the chain, so a connection is never taken for the first departure ("leave for the airport")
    for chain in chains:
        if chain[-1]["arr"] + LANDED_SHOWN < now:
            continue
        return [] if chain[0]["dep"] - now > timedelta(hours=18) else chain
    return []


def stage(legs: list[dict[str, Any]], now: datetime) -> dict[str, Any] | None:
    """What the card says right now, or None when there's no trip today (or it's over)."""
    chain = trip(legs, now)
    if not chain:
        return None
    first, last = chain[0], chain[-1]
    for i, leg in enumerate(chain):
        board, nxt = leg["dep"] - BOARDING, chain[i + 1] if i + 1 < len(chain) else None
        name = leg["code"] or "your flight"
        if i == 0 and now < leg["dep"] - TRAVEL_LEAD + LEAVE_SOUND and now < board:
            leave = leg["dep"] - TRAVEL_LEAD
            tail = f" · {name} to {destination(leg)} boards {_clock(board)}"
            if now < leave - LEAVE_SOUND:
                return {"key": f"{leg['key']}|leave", "text": f"Leave for the airport by {_clock(leave)}{tail}",
                        "sound": False}
            if now < leave:  # the one moment worth a sound
                return {"key": f"{leg['key']}|leave-soon", "text": f"Time to head out: leave by {_clock(leave)}{tail}",
                        "sound": True}
            return {"key": f"{leg['key']}|leave-now", "text": f"Leave for the airport now{tail}", "sound": False}
        if now < board:
            if i == 0:
                return {"key": f"{leg['key']}|board", "text": f"{name} to {destination(leg)} boards {_clock(board)} · "
                                                              f"departs {_clock(leg['dep'])}", "sound": False}
            break
        if now < leg["dep"]:
            return {"key": f"{leg['key']}|boarding", "text": f"Boarding now: {name} to {destination(leg)} · departs "
                                                             f"{_clock(leg['dep'])}", "sound": False}
        if now < leg["arr"]:
            then = f" · then {nxt['code'] or 'the connection'} at {_clock(nxt['dep'])}" if nxt else ""
            return {"key": f"{leg['key']}|air", "text": f"In the air to {destination(leg)} · lands {_clock(leg['arr'])}{then}",
                    "sound": False}
        if nxt is not None and now < nxt["dep"] - BOARDING:
            return {"key": f"{leg['key']}|connect", "text": f"{destination(leg)}: {_span(nxt['dep'] - now)} to your "
                    f"connection · {nxt['code'] or 'it'} boards {_clock(nxt['dep'] - BOARDING)}", "sound": False}
    if last["arr"] <= now < last["arr"] + LANDED_SHOWN:
        return {"key": f"{last['key']}|landed", "text": f"Landed in {destination(last)} · that's the trip done",
                "sound": False, "clear_after_s": 180}
    for leg in chain:  # between legs: boarding or in the air for a later leg
        if leg["dep"] - BOARDING <= now < leg["arr"]:
            return stage([leg], now)
    return None


class TravelCard:
    def __init__(self, db: Any, clock: Any, flight: Any = None, push: Any = None, quiet: Any = None) -> None:
        self.db = db
        self.clock = clock
        self.flight = flight  # the flight watcher: its legs come from the real calendar only
        self.push = push
        self.quiet = quiet
        self._task: asyncio.Task[Any] | None = None

    def _last(self) -> dict[str, Any]:
        try:
            data = json.loads(self.db.get_setting(KEY, "{}") or "{}")
        except json.JSONDecodeError:
            return {}
        return data if isinstance(data, dict) else {}

    async def tick(self) -> dict[str, Any] | None:
        if self.flight is None or self.push is None:
            return None
        try:
            await self.flight.refresh()
        except Exception:  # noqa: BLE001
            log.debug("travel card: legs refresh failed", exc_info=True)
        now = self.clock.now()
        now_stage = stage(list(getattr(self.flight, "legs", []) or []), now)
        last = self._last()
        if now_stage is None or now_stage["text"] == last.get("text"):
            return None
        quiet = bool(self.quiet()) if self.quiet is not None else False
        legs = sorted(getattr(self.flight, "legs", []) or [], key=lambda leg: leg["dep"])
        ahead = [leg for leg in legs if leg["dep"] >= now - timedelta(hours=12)]
        trip_day = ahead[0]["dep"].date().isoformat() if ahead else ""
        sounded = bool(last.get("sounded")) and last.get("trip") == trip_day  # an earlier trip's sound doesn't count
        silent = quiet or not now_stage["sound"] or sounded  # one sound per trip, at most
        try:
            await self.push.send("Travel day", now_stage["text"], tag=TAG, url="/?tab=Today", silent=silent,
                                 expires_in=float(now_stage.get("clear_after_s") or 0), ttl=1800)
        except Exception:  # noqa: BLE001
            log.warning("travel card push failed", exc_info=True)
            return None
        self.db.set_setting(KEY, json.dumps({"text": now_stage["text"], "key": now_stage["key"],
                                             "trip": trip_day, "sounded": sounded or not silent}))
        return {**now_stage, "silent": silent}

    def start(self, interval: float = 120.0) -> None:
        async def loop() -> None:
            while True:
                try:
                    await self.tick()
                except Exception:  # noqa: BLE001
                    log.exception("travel card tick failed")
                await asyncio.sleep(interval)

        self._task = asyncio.get_running_loop().create_task(loop(), name="travel-card")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
