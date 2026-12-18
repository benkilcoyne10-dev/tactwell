"""Live flight status for the legs on the user's calendar: gate changes, delays and cancellations, pushed the
moment they change, so Basil knows before the airline app nags.

The source is FlightStats' public flight-tracker page, read with plain code: the only things sent are the
flight number and the date, nothing about the user. The page carries the flight as JSON. Each leg is checked from
4 hours before departure until it lands, every 10 minutes; between trips (the user flies a few times a year) it
does nothing. The first look at a leg is the baseline and says nothing; after that a new departure gate, a
departure time that moved by 15 minutes or more, a cancellation or a diversion goes to his phone as urgent
(a gate change at 10:40 PM can't wait for morning), never spoken aloud in the room.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from datetime import datetime, timedelta
from typing import Any, Awaitable, Callable

log = logging.getLogger(__name__)

SOURCE = "https://www.flightstats.com/v2/flight-tracker/{carrier}/{number}?year={y}&month={m}&date={d}"
UA = "Mozilla/5.0 (compatible; BasilFlightWatch/1.0; personal flight check)"
WINDOW_BEFORE = timedelta(hours=4)
ASKED_BEFORE = timedelta(hours=24)  # when the user asks, tomorrow's flight counts too
INTERVAL_S = 600.0
DELAY_STEP_MIN = 15
STATE_KEY = "flightwatch.state"
CODE = re.compile(r"^([A-Z0-9]{2})\s?(\d{1,4})$")

Fetch = Callable[[str], Awaitable[str]]


async def http_get(url: str) -> str:
    import aiohttp

    timeout = aiohttp.ClientTimeout(total=60)
    async with aiohttp.ClientSession(timeout=timeout, headers={"User-Agent": UA}) as session:
        async with session.get(url) as resp:
            if resp.status != 200:
                raise RuntimeError(f"HTTP {resp.status}")
            return await resp.text()


def next_data(html: str) -> dict[str, Any]:
    """The page's ``__NEXT_DATA__`` object (assigned in a script, so matched by braces, strings respected)."""
    start = html.find("__NEXT_DATA__")
    brace = html.find("{", start) if start >= 0 else -1
    if brace < 0:
        raise ValueError("no flight data on the page")
    depth, in_str, esc = 0, False, False
    for i in range(brace, len(html)):
        ch = html[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
        elif ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return json.loads(html[brace:i + 1])
    raise ValueError("the flight data on the page was cut off")


def _get(d: Any, *path: str) -> Any:
    for key in path:
        if not isinstance(d, dict):
            return None
        d = d.get(key)
    return d


def parse_flight(data: dict[str, Any]) -> dict[str, Any] | None:
    """The fields that matter for one flight, or None when the page holds no single flight."""
    fl = _get(data, "props", "initialState", "flightTracker", "flight")
    if not isinstance(fl, dict) or not fl:
        return None
    dep, arr = fl.get("departureAirport") or {}, fl.get("arrivalAirport") or {}
    status, note, sched = fl.get("status") or {}, fl.get("flightNote") or {}, fl.get("schedule") or {}
    delay = _get(status, "delay", "departure", "minutes")
    return {
        "from": dep.get("iata") or dep.get("fs") or "", "to": arr.get("iata") or arr.get("fs") or "",
        "status": str(status.get("status") or status.get("statusDescription") or ""),
        "dep_gate": str(dep.get("gate") or ""), "dep_terminal": str(dep.get("terminal") or ""),
        "arr_gate": str(arr.get("gate") or ""), "arr_terminal": str(arr.get("terminal") or ""),
        "dep_sched": sched.get("scheduledDeparture"), "dep_est": sched.get("estimatedActualDeparture"),
        "arr_est": sched.get("estimatedActualArrival"),
        "delay_min": int(delay) if isinstance(delay, (int, float)) else 0,
        "canceled": bool(note.get("canceled")) or "cancel" in str(status.get("status") or "").lower(),
        "diverted": bool(note.get("diverted") or status.get("diverted")),
    }


def _clock(iso: Any) -> str:
    try:
        return datetime.fromisoformat(str(iso)).strftime("%I:%M %p").lstrip("0")
    except (TypeError, ValueError):
        return ""


def changes(code: str, old: dict[str, Any] | None, new: dict[str, Any]) -> list[str]:
    """What changed since the last look, in one short line each. The first look has nothing to compare, but a
    cancellation, a diversion or a delay already posted is still told."""
    old = old or {}
    out: list[str] = []
    if new["canceled"] and not old.get("canceled"):
        out.append(f"{code} is canceled.")
    if new["diverted"] and not old.get("diverted"):
        out.append(f"{code} has been diverted.")
    if new["dep_gate"] and old.get("dep_gate") and new["dep_gate"] != old["dep_gate"]:
        where = f", Terminal {new['dep_terminal']}" if new["dep_terminal"] else ""
        out.append(f"{code} gate change: now {new['dep_gate']}{where} (was {old['dep_gate']}).")
    if abs(new["delay_min"] - int(old.get("delay_min") or 0)) >= DELAY_STEP_MIN and not new["canceled"]:
        when = _clock(new["dep_est"])
        if new["delay_min"] >= DELAY_STEP_MIN:
            out.append(f"{code} now leaves {when or 'later'} ({new['delay_min']} min late).")
        else:
            out.append(f"{code} is back on time{f', leaving {when}' if when else ''}.")
    return out


class FlightWatch:
    def __init__(self, db: Any, clock: Any, legs: Callable[[], Awaitable[list[dict[str, Any]]]],
                 notify: Callable[[str], Awaitable[Any]] | None = None, fetch: Fetch | None = None) -> None:
        self.db = db
        self.clock = clock
        self.legs = legs  # the calendar's flight legs (cos/flying.py), refreshed by the caller
        self.notify = notify
        self.fetch: Fetch = fetch or http_get
        self._task: asyncio.Task[Any] | None = None

    def state(self) -> dict[str, Any]:
        try:
            data = json.loads(self.db.get_setting(STATE_KEY, "{}") or "{}")
        except json.JSONDecodeError:
            data = {}
        return data if isinstance(data, dict) else {}

    def _watched(self, legs: list[dict[str, Any]], now: datetime,
                 before: timedelta = WINDOW_BEFORE) -> list[dict[str, Any]]:
        state = self.state()

        def late(leg: dict[str, Any]) -> timedelta:  # a delayed flight is watched until it can really have landed
            m = CODE.match(str(leg["code"]).strip())
            seen = state.get(f"{m.group(1)} {m.group(2)}|{leg['dep'].date().isoformat()}") if m else None
            return timedelta(minutes=max(0, int((seen or {}).get("delay_min") or 0)))

        return [leg for leg in legs if CODE.match(str(leg.get("code") or "").strip())
                and leg["dep"] - before <= now <= leg["arr"] + timedelta(minutes=30) + late(leg)]

    async def check(self, before: timedelta = WINDOW_BEFORE) -> list[dict[str, Any]]:
        """One look at every leg in its window; pushes what changed. Returns what each leg looks like now."""
        async with self.__dict__.setdefault("_checking", asyncio.Lock()):  # "check now" beside the timed pass
            return await self._check(before)

    async def _check(self, before: timedelta) -> list[dict[str, Any]]:
        now = self.clock.now()
        legs = self._watched(await self.legs(), now, before)
        state = self.state()
        seen: list[dict[str, Any]] = []
        for leg in legs:
            m = CODE.match(str(leg["code"]).strip())
            if not m:
                continue
            code = f"{m.group(1)} {m.group(2)}"
            day = leg["dep"].date()
            url = SOURCE.format(carrier=m.group(1), number=m.group(2), y=day.year, m=day.month, d=day.day)
            try:
                flight = parse_flight(next_data(await self.fetch(url)))
            except Exception as exc:  # noqa: BLE001 - the next look tries again
                log.info("flight status for %s failed: %s", code, exc)
                continue
            if flight is None:
                continue
            key = f"{code}|{day.isoformat()}"
            lines = changes(code, state.get(key), flight)
            if lines and self.notify is not None:
                try:
                    await self.notify(" ".join(lines))
                except Exception:  # noqa: BLE001
                    log.exception("telling the user about %s failed", code)
                    continue  # keep the old state so the next look tells him
            state[key] = {**flight, "checked": now.isoformat(timespec="minutes")}
            seen.append({"code": code, **flight})
        cutoff = (now - timedelta(days=3)).date().isoformat()
        state = {k: v for k, v in state.items() if k.split("|")[-1] >= cutoff}
        self.db.set_setting(STATE_KEY, json.dumps(state, default=str))
        return seen

    def status(self) -> list[dict[str, Any]]:
        today = self.clock.now().date().isoformat()
        return [{"flight": k.split("|")[0], **v} for k, v in self.state().items() if k.split("|")[-1] >= today]

    async def _loop(self, interval: float) -> None:
        while True:
            try:
                await self.check()
            except Exception:  # noqa: BLE001
                log.exception("flight watch failed")
            await asyncio.sleep(interval)

    def start(self, interval: float = INTERVAL_S) -> None:
        if self._task is None:
            self._task = asyncio.get_running_loop().create_task(self._loop(interval), name="flightwatch")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self._task = None


def register_flightwatch_tools(registry: Any, watch: FlightWatch) -> None:
    from ..skills.registry import Tool, obj_schema

    async def flight_status(a: dict[str, Any], c: Any) -> Any:
        found = [] if a.get("check_now") else watch.status()
        found = found or await watch.check(ASKED_BEFORE)
        return {"flights": found, "note": "Live from FlightStats for the legs on the user's calendar (gate, terminal, "
                                          "delay, cancellation). Empty when no leg departs within 24 hours or the page "
                                          "could not be read."}

    registry.register(Tool("flight_status", "Live status of the user's flights in the next 24 hours from the calendar legs: departure "
                           "gate and terminal, arrival gate, delay, cancellation. check_now looks again now.",
                           obj_schema({"check_now": {"type": "boolean"}}), flight_status, category="info",
                           timeout_s=90))
