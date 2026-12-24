"""The internet connection ("If internet goes down again recheck every 7 min").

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

Offline mode: with DNS out, the 5-minute check alone would leave Basil trying Claude and sitting through the DNS
wait for minutes, and a cloud ask could get a made-up answer. So there's also a cheap line check every FAST_EVERY_S
seconds (a name lookup and a TCP connect, no TLS, nothing downloaded): FAST_MISSES misses in a row and Basil is
offline at once; while offline, the first good one runs the full check, so "back" is known in seconds. Offline, a
cloud ask (mail, Docs, calendar, Spotify, the web, weather) gets OFFLINE_REPLY in code instead of a model's guess.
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

# both by name, never a bare IP: an outage can be DNS only ("getaddrinfo failed"), and Basil's services all
# need names to work, so a check that skips DNS would say "up" while everything else failed
PROBES = ("https://www.gstatic.com/generate_204", "https://www.cloudflare.com/cdn-cgi/trace")
UP_EVERY_S = 300        # while it's up
DOWN_EVERY_S = 7 * 60   # while it's down: The user's seven minutes
CONFIRM_S = 30          # one failure is re-tried this soon before it counts
ANNOUNCE_MIN = 7        # outages this long or longer get a "back" notice
FAST_EVERY_S = 5        # the cheap line check (offline mode)
FAST_MISSES = 2         # misses in a row before it counts as offline
FAST_TIMEOUT_S = 2.0    # a lookup or connect slower than this is a miss (Windows waits 20-30 s on dead DNS)
OFFLINE_REPLY = "I'm offline, so no email, Docs or Spotify. Lights, timers and reminders still work."
NO_MIND_REPLY = "I'm offline, so I need the internet for that one. Lights, timers and reminders still work."
# asks that need the internet: answered with OFFLINE_REPLY while offline, never handed to a model that can't do them
_CLOUD_ASK = re.compile(
    r"\b(?:e-?mails?|gmail|inbox|google (?:docs?|drive|sheets?|slides?)|docs?|spreadsheet|calendar|"
    r"spotify|playlist|song|music|podcast|weather|forecast|search (?:the )?(?:web|internet|online)|"
    r"google (?:it|that|for)|look (?:it|that) up online|news|youtube|garmin|flight)\b", re.I)
KEY = "net.outages"
KEEP = 10


def _mins(seconds: float) -> int:
    return max(1, round(seconds / 60))


def _clock(ts: float) -> str:
    return datetime.fromtimestamp(ts).strftime("%I:%M %p").lstrip("0")


class NetWatch:
    def __init__(self, db: Any = None, bus: Any = None, notify: Any = None, probe: Any = None,
                 time_fn: Any = time.time, sleep_fn: Any = None, fast_probe: Any = None,
                 fast_timeout_s: float = FAST_TIMEOUT_S) -> None:
        self.db, self.bus, self.notify = db, bus, notify
        self.saved: list[Any] = []  # text -> the last saved reading's line, or None
        self._probe = probe or self._https_probe
        self._fast_probe = fast_probe or self._line_probe
        self.fast_timeout_s = fast_timeout_s
        self._misses = 0
        self._lookup: asyncio.Task[Any] | None = None  # a quick check still waiting on the OS (dead DNS)
        self._fast_task: asyncio.Task[Any] | None = None
        self.enabled_fn: Any = None  # () -> bool: offline mode switched on (the app's "23-offline-mode" flag)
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

    async def _line_probe(self) -> bool:
        """A name lookup and a TCP connect to either probe host: no TLS, nothing downloaded."""
        from urllib.parse import urlsplit

        for url in PROBES:
            try:
                _, writer = await asyncio.open_connection(urlsplit(url).hostname, 443)
            except Exception:  # noqa: BLE001 - no DNS, no route: try the other host
                continue
            writer.close()
            return True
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
            await self._went_down(now)
        self.online = up
        return up

    async def _went_down(self, now: float) -> None:
        self.down_since = now
        self.online = False
        log.warning("internet down; rechecking every %d min", DOWN_EVERY_S // 60)
        if self.bus is not None:
            await self.bus.publish("net.down", {"since": now})

    async def _fast_reachable(self) -> bool:
        """One quick check, never longer than ``fast_timeout_s``. A lookup the OS is still sitting on is a miss, and
        no second one is started behind it (threads would pile up on dead DNS)."""
        if self._lookup is not None and not self._lookup.done():
            return False
        self._lookup = asyncio.ensure_future(self._fast_probe())
        try:
            return bool(await asyncio.wait_for(asyncio.shield(self._lookup), self.fast_timeout_s))
        except Exception:  # noqa: BLE001 - slow, no DNS, no route: a miss
            return False

    async def fast_tick(self) -> None:
        """The cheap line check: two misses in a row and Basil is offline now; offline, a good one runs the full
        check so "back" is confirmed over HTTPS at once."""
        if await self._fast_reachable():
            self._misses = 0
            if self.online is False:
                await self.check()
            return
        self._misses += 1
        if self._misses >= FAST_MISSES and self.online is not False:
            await self._went_down(self._time())

    def offline(self) -> bool:
        """Offline mode is on: the line is down and the switch for it isn't off."""
        if self.online is not False:
            return False
        try:
            return bool(self.enabled_fn()) if self.enabled_fn is not None else True
        except Exception:  # noqa: BLE001
            return True

    async def offline_instant(self, t: str, person: bool) -> tuple[str, str] | None:
        """Offline, a cloud ask gets the honest line at once (an instant answer), not a model's guess."""
        if not self.offline():
            return None
        for saved in self.saved:  # an ask Basil has a last reading for says that, with its time
            line = saved(t or "")
            if line:
                return line, "offline"
        if not _CLOUD_ASK.search(t or ""):
            return None
        log.info("offline: %r needs the internet; said so", (t or "")[:60])
        return OFFLINE_REPLY, "offline"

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
                      r"|(?:are (?:we|you)|am i) (?:online|offline|(?:still )?connected(?: to the (?:internet|wifi|wi-fi))?)|is the fiber (?:down|up|working))\??$", re.I)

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

        async def fast() -> None:
            while True:
                await asyncio.sleep(FAST_EVERY_S)
                try:
                    await self.fast_tick()
                except Exception:  # noqa: BLE001
                    log.exception("quick internet check failed")

        loop_ = asyncio.get_running_loop()
        self._task = loop_.create_task(loop(), name="netwatch")
        self._fast_task = loop_.create_task(fast(), name="netwatch-fast")

    async def stop(self) -> None:
        for task in (self._task, self._fast_task):
            if task is not None:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
