"""Quiet while flying: during a flight on the user's calendar, non-urgent notices are held, and after the
last leg of a hop lands they arrive as one "while you were flying" summary.

Legs come from the real calendar only (never the fixture provider), refreshed every 15 minutes, so the
Notifier's quiet check stays synchronous and cheap. The summary carries the held notes themselves
(not "you have messages"), so it passes the not-naggy rule; urgent notices are never held.
"""
from __future__ import annotations

import asyncio
import logging
import re
import time
from datetime import datetime, timedelta
from typing import Any, Callable

from ..integrations.airports import FLIGHT_RE

log = logging.getLogger(__name__)

CODE_RE = re.compile(r"\b([A-Z]{2})\s?(\d{3,4})\b")
REFRESH_S = 15 * 60
LANDED_KEY = "flying.summarised"
LANDING_DELAY = timedelta(minutes=10)  # the landing brief waits for the taxi, not the wheels touching down


def _when(value: Any, tz: Any) -> datetime | None:
    text = str(value or "")
    if len(text) <= 10:
        return None
    try:
        moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment.replace(tzinfo=tz) if moment.tzinfo is None else moment


def flight_legs(events: list[dict[str, Any]], tz: Any = None) -> list[dict[str, Any]]:
    legs = []
    for e in events:
        title = str(e.get("title") or "")
        if e.get("all_day") or not FLIGHT_RE.search(title):
            continue
        dep, arr = _when(e.get("start"), tz), _when(e.get("end"), tz)
        if dep is None or arr is None or arr <= dep:
            continue
        code = CODE_RE.search(title)
        legs.append({"title": title, "dep": dep, "arr": arr, "code": f"{code[1]} {code[2]}" if code else "",
                     "key": f"{title}|{dep.isoformat()}", "location": str(e.get("location") or "")})
    return sorted(legs, key=lambda l: l["dep"])


def final_leg(leg: dict[str, Any], legs: list[dict[str, Any]], gap: timedelta = timedelta(hours=12)) -> bool:
    """The last leg of a trip: nothing else departs within 12 hours of its landing (a connection would)."""
    return not any(o is not leg and leg["arr"] <= o["dep"] < leg["arr"] + gap for o in legs)


class FlightQuiet:
    def __init__(self, db: Any, clock: Any, google: Any = None, notifier: Any = None,
                 time_fn: Callable[[], float] = time.time) -> None:
        self.db = db
        self.clock = clock
        self.google = google
        self.notifier = notifier
        self._time = time_fn
        self.legs: list[dict[str, Any]] = []
        self.meetings: list[tuple[datetime, datetime]] = []  # timed events with other people
        self._fetched = 0.0
        self._task: asyncio.Task | None = None
        # set by the app: async (leg) -> str, the landing brief for the last leg of a trip (where, the weather
        # on the ground, what's next); and the push service, for a silent push when the brief lands in quiet hours
        self.landing_brief: Any = None
        self.push: Any = None

    @property
    def real(self) -> bool:
        return self.google is not None and getattr(self.google, "name", "") != "fixture"

    async def refresh(self, force: bool = False) -> None:
        if not self.real or (not force and self._time() - self._fetched < REFRESH_S):
            return
        now = self.clock.now()
        try:
            events = await self.google.events(now - timedelta(hours=18), now + timedelta(hours=30))
        except Exception:  # noqa: BLE001
            log.debug("flight legs refresh failed", exc_info=True)
            return
        self.legs = flight_legs(events, now.tzinfo)
        spans = [(_when(e.get("start"), now.tzinfo), _when(e.get("end"), now.tzinfo)) for e in events
                 if e.get("attendees") and not e.get("all_day")]
        self.meetings = [(a, b) for a, b in spans if a is not None and b is not None]
        self._fetched = self._time()

    def current(self, moment: datetime | None = None) -> dict[str, Any] | None:
        """The leg the user is on right now, if any."""
        moment = moment or self.clock.now()
        for leg in self.legs:
            if leg["dep"] <= moment < leg["arr"]:
                return leg
        return None

    def in_meeting(self, moment: datetime | None = None) -> bool:
        moment = moment or self.clock.now()
        return any(a <= moment < b for a, b in self.meetings)

    def _done(self) -> set[str]:
        return set(filter(None, (self.db.get_setting(LANDED_KEY, "") or "").split("\n")))

    async def tick(self) -> dict[str, Any] | None:
        """After a leg lands, send one summary of what was held during it (once per leg). The last leg of a trip
        gets the landing brief instead, ten minutes after it lands: where he is, the weather on the ground, the
        next thing on the calendar, and what was held while he flew."""
        await self.refresh()
        now = self.clock.now()
        done = self._done()
        for leg in self.legs:
            if leg["key"] in done or leg["arr"] > now or now - leg["arr"] > timedelta(hours=6):
                continue
            brief_due = self.landing_brief is not None and final_leg(leg, self.legs)
            if brief_due and now < leg["arr"] + LANDING_DELAY:
                continue  # still taxiing: the brief goes out once he can look at his phone
            done.add(leg["key"])
            # oldest first: a sorted list would trim by flight code and could forget the leg just summed up
            kept = [k for k in (self.db.get_setting(LANDED_KEY, "") or "").split("\n") if k and k != leg["key"]]
            self.db.set_setting(LANDED_KEY, "\n".join(kept[-39:] + [leg["key"]]))
            rows = self.db.query("SELECT id, text FROM notifications WHERE held_for_quiet=1 AND seen=0 AND ts>=? "
                                 "AND ts<? ORDER BY id", (leg["dep"].timestamp(), leg["arr"].timestamp()))
            if self.notifier is None:
                continue
            texts: list[str] = []
            for r in rows:
                if r["text"] not in texts:
                    texts.append(r["text"])
            shown = "; ".join(texts[:3]) + (f"; +{len(texts) - 3} more" if len(texts) > 3 else "")
            name = f" ({leg['code']})" if leg["code"] else ""
            if brief_due:
                return await self._land(leg, shown, [int(r["id"]) for r in rows])
            if not rows:
                continue
            text = f"While you were flying{name}: {shown}"
            self.notifier.mark_seen([int(r["id"]) for r in rows])
            return await self.notifier.notify("flight", text)
        return None

    async def _land(self, leg: dict[str, Any], held: str, held_ids: list[int]) -> dict[str, Any] | None:
        try:
            brief = str(await self.landing_brief(leg) or "")
        except Exception:  # noqa: BLE001  (no weather or calendar: still say what was held)
            log.debug("landing brief failed", exc_info=True)
            brief = ""
        text = " ".join(filter(None, [brief, f"While you flew: {held.rstrip('.')}." if held else ""])).strip()
        if not text:
            return None
        if held_ids:
            self.notifier.mark_seen(held_ids)
        item = await self.notifier.notify("flight", text, speak=False)
        if item.get("held_for_quiet") and self.push is not None:
            # landing after midnight is quiet hours: the brief still reaches the phone, without a sound,
            # and isn't held again for the morning
            try:
                await self.push.send("Landed", text, tag="basil-flight", url="/?tab=Today", silent=True)
            except Exception:  # noqa: BLE001
                log.debug("silent landing push failed", exc_info=True)
            if item.get("id"):
                self.notifier.mark_seen([int(item["id"])])
        return item

    def start(self, interval: float = 60.0) -> None:
        async def loop() -> None:
            await asyncio.sleep(15)
            while True:
                try:
                    await self.tick()
                except Exception:  # noqa: BLE001
                    log.exception("flight quiet tick failed")
                await asyncio.sleep(interval)

        self._task = asyncio.get_running_loop().create_task(loop(), name="flight-quiet")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
