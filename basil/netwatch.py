"""The internet connection (the user, 2026-11-28: "If internet goes down again recheck every 7 min").

The new house's fiber went in today and dropped once that afternoon: Google, the weather and Garmin all failed
at once and nothing said why. So Basil watches the line himself:

* every 5 minutes while it's up, a tiny check against two independent hosts (Google's connectivity page and
  Cloudflare). Up if either answers;
* one failed check is re-tried after 30 seconds before it counts, so a blip isn't an outage;
* while it's down, he rechecks **every 7 minutes**, as the user asked, and Systems says so ("down 14 min,
  rechecking every 7 min");
* when it's back he says how long it was out, but only for outages of 7 minutes or more (shorter ones are
  logged, not announced: smart, not naggy). "net.back" goes out on the bus so other parts can catch up.

"Is the internet down?" is answered in code. The last outages are kept for Systems.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from datetime import datetime
from typing import Any

log = logging.getLogger(__name__)

# both by name, never a bare IP: the outage on Nov 28 was DNS ("getaddrinfo failed"), and Basil's services all
# need names to work, so a check that skips DNS would say "up" while everything else failed
PROBES = ("https://www.gstatic.com/generate_204", "https://www.cloudflare.com/cdn-cgi/trace")
UP_EVERY_S = 300        # while it's up
DOWN_EVERY_S = 7 * 60   # while it's down: The user's seven minutes
CONFIRM_S = 30          # one failure is re-tried this soon before it counts
ANNOUNCE_MIN = 7        # outages this long or longer get a "back" notice
KEY = "net.outages"
KEEP = 10


def _mins(seconds: float) -> int:
    return max(1, round(seconds / 60))


def _clock(ts: float) -> str:
    return datetime.fromtimestamp(ts).strftime("%I:%M %p").lstrip("0")


class NetWatch:
    def __init__(self, db: Any = None, bus: Any = None, notify: Any = None, probe: Any = None,
                 time_fn: Any = time.time, sleep_fn: Any = None) -> None:
        self.db, self.bus, self.notify = db, bus, notify
        self._probe = probe or self._https_probe
        self._time = time_fn
        self._sleep = sleep_fn or asyncio.sleep
        self.online: bool | None = None  # None until the first check
        self.offline_help = ""  # offline mode: what still works and what waits for the line (set by the app)
        self.pending_fn: Any = None  # offline mode: what's held to send when the line is back ("2 phone notices …")
        self.down_since: float | None = None
        self.checked_at: float | None = None
        self._task: asyncio.Task[Any] | None = None

    # ------------------------------------------------------------------ checking
    async def _https_probe(self) -> bool:
        import aiohttp

        timeout = aiohttp.ClientTimeout(total=8)
        async with aiohttp.ClientSession(timeout=timeout) as s:
            for url in PROBES:
                try:
                    async with s.get(url, allow_redirects=False) as r:
                        if r.status < 500:
                            return True
                except Exception:  # noqa: BLE001 - no DNS, no route, timeout: try the other host
                    continue
        return False

    async def _reachable(self) -> bool:
        try:
            return bool(await self._probe())
        except Exception:  # noqa: BLE001
            return False

    on_up: Any = None  # async () -> Any, after each good check that isn't a recovery

    async def check(self) -> bool:
        """One round: up or down, with a re-try before calling it down. Handles the change either way."""
        up = await self._reachable()
        if not up and self.online is not False:
            await self._sleep(CONFIRM_S)  # a blip isn't an outage
            up = await self._reachable()
        now = self._time()
        self.checked_at = now
        if up and self.online is False:
            await self._back(now)
        elif up and self.on_up is not None:  # anything left unsent from a restart or a failed try goes now
            try:
                await self.on_up()
            except Exception:  # noqa: BLE001
                log.exception("sending what was waiting for the internet failed")
        elif not up and self.online is not False:
            self.down_since = now
            log.warning("internet down; rechecking every %d min", DOWN_EVERY_S // 60)
            if self.bus is not None:
                await self.bus.publish("net.down", {"since": now})
        self.online = up
        return up

    async def _back(self, now: float) -> None:
        start = self.down_since or now
        minutes = _mins(now - start)
        self.down_since = None
        self._remember({"start": start, "end": now, "minutes": minutes})
        log.info("internet back after %d min", minutes)
        if self.bus is not None:
            await self.bus.publish("net.back", {"since": start, "minutes": minutes})
        if self.notify is not None and minutes >= ANNOUNCE_MIN:
            try:
                await self.notify(f"The internet was out for {minutes} minutes (from {_clock(start)}). It's back, "
                                  "and mail, the calendar and the weather are catching up.")
            except Exception:  # noqa: BLE001
                log.debug("internet-back notice failed", exc_info=True)

    # ------------------------------------------------------------------ history and status
    def outages(self) -> list[dict[str, Any]]:
        if self.db is None:
            return []
        try:
            rows = json.loads(self.db.get_setting(KEY, "[]") or "[]")
        except ValueError:
            return []
        return rows if isinstance(rows, list) else []

    def _remember(self, outage: dict[str, Any]) -> None:
        if self.db is not None:
            self.db.set_setting(KEY, json.dumps((self.outages() + [outage])[-KEEP:]))

    def next_delay(self) -> float:
        return DOWN_EVERY_S if self.online is False else UP_EVERY_S

    def summary(self) -> str:
        if self.online is None:
            return "I haven't checked the internet yet."
        if self.online is False:
            mins = _mins(self._time() - (self.down_since or self._time()))
            return (f"The internet's been down for {mins} minute{'s' if mins != 1 else ''}. "
                    f"I recheck every {DOWN_EVERY_S // 60} minutes and I'll tell you when it's back."
                    + (f" {self.offline_help}" if self.offline_help else "") + self._pending())
        last = (self.outages() or [None])[-1]
        tail = f" The last outage was {last['minutes']} minutes, from {_clock(last['start'])}." if last else ""
        return "The internet is up." + tail

    def _pending(self) -> str:
        try:
            line = self.pending_fn() if self.pending_fn else ""
        except Exception:  # noqa: BLE001
            return ""
        return f" {line}" if line else ""

    def systems_line(self) -> dict[str, Any] | None:
        if self.online is None:
            return None
        if self.online is False:
            mins = _mins(self._time() - (self.down_since or self._time()))
            return {"key": "internet", "label": "Internet", "ok": False,
                    "value": f"down {mins} min, rechecking every {DOWN_EVERY_S // 60} min"}
        return {"key": "internet", "label": "Internet", "value": "online", "ok": True}

    # ------------------------------------------------------------------ "is the internet down?", in code
    _ASK = re.compile(r"^(?:is (?:the )?(?:internet|wifi|wi-fi|network)(?: connection)? (?:down|up|out|working|ok|okay)"
                      r"|(?:how'?s|how is) (?:the )?(?:internet|wifi|wi-fi|network|connection)"
                      r"|(?:are we|am i) (?:online|offline)|is the fiber (?:down|up|working))\??$", re.I)

    async def instant(self, t: str, person: bool) -> tuple[str, str] | None:
        if not self._ASK.match(t.strip()):
            return None
        if self.online is None or (self.checked_at and self._time() - self.checked_at > UP_EVERY_S + 60):
            await self.check()
        return self.summary(), "netwatch"

    # ------------------------------------------------------------------ the loop
    def start(self) -> None:
        async def loop() -> None:
            while True:
                try:
                    await self.check()
                except Exception:  # noqa: BLE001
                    log.exception("internet check failed")
                await self._sleep(self.next_delay())

        self._task = asyncio.get_running_loop().create_task(loop(), name="netwatch")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
