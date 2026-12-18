"""Basil's Garmin job: health numbers, workouts and lift sets kept current without tripping Garmin's limits.

Every 10 minutes from 6 AM to 11 PM (Central unless BASIL_TIMEZONE says otherwise), hourly overnight, and the night
wait ends at 6 sharp. Not faster: Garmin Connect rate-limits, and hammering it can get the account locked for a
while. The 3-day sleep/HRV pull runs at most hourly; the rounds between take today's step/HR/stress card and the
activity list (two calls), plus today's sleep and HRV while either is still missing. When a new activity shows up,
every 2 minutes for 20 minutes, because Garmin posts an activity's summary before its sets; a strength session is announced once two pulls of its sets agree.

One signed-in client is kept between rounds (garminconnect refreshes the saved tokens itself and writes them back to
the token folder), so a round is a few data calls, never a sign-in. A 429 backs off 30 min, 1 h, 2 h... up to 6 h;
a rejected sign-in 1 h, 2 h... up to 12 h (the user gets one notice: only he can sign in again). The backoff is kept in
settings, so a restart doesn't knock on Garmin's door early. Every failure is logged and lands in garmin.last_sync,
which Systems, the startup check and doing_now read. Error text is scrubbed of anything token-shaped; credentials
are never logged.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from .health import HISTORY_DAYS, garmin_error_kind

log = logging.getLogger(__name__)

DAY_EVERY_S = 600.0
NIGHT_EVERY_S = 3600.0
FAST_EVERY_S = 120.0
SETTLE_S = 1200.0
FULL_EVERY_S = 3600.0
DAY_START, DAY_END = 6, 23  # local hours: 6 AM to 11 PM is daytime
FIRST_DELAY_S = 60.0
ACTIVITY_DAYS = 2  # yesterday and today: a workout that ends after midnight still lands
MAX_SET_PULLS = 4  # set lists fetched per round at most, so a backfill spreads out
RATE_BASE_S, RATE_CAP_S = 1800.0, 6 * 3600.0
AUTH_BASE_S, AUTH_CAP_S = 3600.0, 12 * 3600.0
OTHER_AFTER = 3  # plain failures in a row before the job slows down too
OTHER_CAP_S = 3600.0
LAST_KEY = "garmin.last_sync"
BACKOFF_KEY = "garmin.backoff"
STRENGTH_HISTORY_KEY = "garmin.strength_history"

_SECRETISH = re.compile(r"(?i)(bearer\s+|(?:access_|refresh_|oauth_)?token[\"']?\s*[:=]\s*[\"']?|ticket=|"
                        r"password[\"']?\s*[:=]\s*[\"']?|secret[\"']?\s*[:=]\s*[\"']?)[^\s\"',;&]+")
_LONG = re.compile(r"[A-Za-z0-9+_\-=]{40,}")


def safe_error(exc: BaseException) -> str:
    """The error for the log and Systems, without anything that looks like a token."""
    text = f"{type(exc).__name__}: {exc}"
    text = _SECRETISH.sub(lambda m: m.group(1) + "…", text)
    return _LONG.sub("…", text)[:200]


class GarminSync:
    def __init__(self, *, db: Any, health: Any, strength: Any, clock: Any, login: Any, notifier: Any = None,
                 bus: Any = None, insights: Any = None, tz: str = "America/Chicago", time_fn: Any = time.time,
                 sleep: Any = asyncio.sleep) -> None:
        self.db, self.health, self.strength, self.clock = db, health, strength, clock
        self._login = login  # () -> a login callable, or None while not signed in (re-checked on every try)
        self.notifier, self.bus, self.insights = notifier, bus, insights
        self.tz = ZoneInfo(tz or "America/Chicago")
        self._time, self._sleep = time_fn, sleep
        self._client: Any = None
        self._last_full = 0.0
        self._last_stats = 0.0
        self._last_day = ""
        self._plain_fails = 0
        self._lock = asyncio.Lock()
        self._task: asyncio.Task[Any] | None = None
        self.next_at: float | None = None
        try:
            self._backoff: dict[str, Any] = json.loads(db.get_setting(BACKOFF_KEY, "") or "{}")
        except ValueError:
            self._backoff = {}

    # ------------------------------------------------------------------ schedule
    def start(self) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.get_running_loop().create_task(self._loop(), name="garmin-sync")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self._task = None

    async def _loop(self) -> None:
        delay = max(FIRST_DELAY_S, float(self._backoff.get("until") or 0) - self._time())
        while True:
            self.next_at = self._time() + delay
            await self._sleep(delay)
            try:
                await self.run_round()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001  (run_round records its own failures; this keeps the loop alive)
                log.exception("Garmin round failed unexpectedly")
            delay = self.next_delay()

    def next_delay(self, now: float | None = None) -> float:
        """Seconds to the next round: the backoff, the 2-minute re-checks, 10 minutes by day, hourly by night."""
        now = self._time() if now is None else now
        until = float(self._backoff.get("until") or 0)
        if until > now:
            return max(60.0, until - now)
        if self.strength.settling(now):
            return FAST_EVERY_S
        local = datetime.fromtimestamp(now, self.tz)
        if DAY_START <= local.hour < DAY_END:
            return DAY_EVERY_S
        morning = local.replace(hour=DAY_START, minute=0, second=0, microsecond=0)
        if local.hour >= DAY_END:
            morning += timedelta(days=1)
        return max(60.0, min(NIGHT_EVERY_S, morning.timestamp() - now))

    async def reset(self, then: Any = None) -> None:
        """A new sign-in or a disconnect: drop the signed-in client, the backoff and the last result. ``then`` runs
        while no round can, so a running round can't write the old tokens back after they are deleted."""
        async with self._lock:
            if then is not None:
                then()
            self._client, self._backoff, self._plain_fails = None, {}, 0
            self._last_full = self._last_stats = 0.0
            self.db.set_setting(BACKOFF_KEY, "")
            self.db.set_setting(LAST_KEY, "")

    # ------------------------------------------------------------------ one round
    async def run_round(self, *, full: bool | None = None, days: int | None = None) -> dict[str, Any]:
        """Sign in if needed (saved tokens), pull, import, announce; or record why not. Never raises."""
        async with self._lock:
            now = self._time()
            until = float(self._backoff.get("until") or 0)
            if until > now:
                return {"ok": False, "error": "backing off", "retry_at": until,
                        "say": f"Garmin asked Basil to slow down; the next try is at {self._clock(until)}."}
            if self._client is None:
                login = self._login() if callable(self._login) else None
                if login is None:
                    self.db.set_setting(LAST_KEY, json.dumps({"at": time.time(), "ok": False,
                                                              "error": "not signed in"}))
                    return {"ok": False, "error": "not signed in"}
                try:
                    self._client = await asyncio.to_thread(login)  # loads the saved tokens; no password involved
                except Exception as exc:  # noqa: BLE001
                    return await self._failed(exc, now)
            if full is None:
                today = self.clock.now().astimezone(self.tz).date().isoformat()
                full = now - self._last_full >= FULL_EVERY_S - 30 or today != self._last_day
            mode = "full" if full else "light" if now - self._last_stats >= DAY_EVERY_S - 30 else "fast"
            try:
                out = await self.pull(self._client, mode=mode, days=days)
            except Exception as exc:  # noqa: BLE001
                return await self._failed(exc, now)
            if self._backoff:
                self.db.set_setting(BACKOFF_KEY, "")
            self._backoff, self._plain_fails = {}, 0
            return {"ok": True, **out}

    async def pull(self, client: Any, *, mode: str = "full", days: int | None = None) -> dict[str, Any]:
        """One pull with a signed-in client. "full": the daily numbers over the sync window (3 days, or once the
        six-week history) and the activities; "light": today's card (and last night's sleep and HRV while
        missing) and the activities; "fast": the activities."""
        now = self._time()
        today = self.clock.now().astimezone(self.tz).date()
        acts: list[dict[str, Any]] = []
        errors: list[BaseException] = []
        auto = days is None
        if mode == "full":
            window = days or self.health.sync_window(today, bool(self.db.get_setting("garmin.backfilled", "")))
            # once: six weeks of the activity list, so the strength sessions already on the watch get their sets
            # too (pulled a few per round, quietly)
            history = not self.db.get_setting(STRENGTH_HISTORY_KEY, "")
            result = await asyncio.to_thread(self.health.sync_garmin, client, window, today,
                                             activity_days=HISTORY_DAYS if history else ACTIVITY_DAYS, collect=acts,
                                             errors=errors)
            if errors:  # no activity list: the round failed, whatever else came back
                raise errors[0]
            if history and acts:
                self.db.set_setting(STRENGTH_HISTORY_KEY, json.dumps({"at": time.time(), "activities": len(acts)}))
            self._last_full = self._last_stats = now
            self._last_day = today.isoformat()
            log.info("Garmin sync (%d days): %s", window, result)
        else:
            window = 1 if mode == "light" else 0
            # last night often reaches Garmin between the hourly pulls: ask every light round until it is stored
            row = self.health.daily(today.isoformat()) or {}
            night = mode == "light" and (row.get("source") == "demo" or row.get("sleep_hours") is None
                                         or row.get("hrv") is None)
            result = await asyncio.to_thread(self.health.sync_garmin, client, window, today,
                                             activity_days=ACTIVITY_DAYS, collect=acts, stats_only=True, errors=errors,
                                             night=night)
            if errors:
                raise errors[0]
            if mode == "light":
                self._last_stats = now
        strength = await self._strength(client, acts, now)
        record: dict[str, Any] = {"at": time.time(), "ok": True, "mode": mode, **result}
        if strength:
            record["strength"] = [{k: s[k] for k in ("activity_id", "real", "unlabeled")} for s in strength]
        self.db.set_setting(LAST_KEY, json.dumps(record))
        if mode == "full" and auto and window > 3 and result.get("days"):  # the one-time history pull landed
            self.db.set_setting("garmin.backfilled", json.dumps({"at": time.time(), "window": window, **result}))
            if self.insights is not None:
                try:
                    log.info("Patterns after the Garmin history pull: %s", await asyncio.to_thread(self.insights.scan, force=True))
                except Exception as exc:  # noqa: BLE001
                    log.warning("Pattern scan after the Garmin history pull failed: %s", exc)
        if self.bus is not None and mode != "fast":
            await self.bus.publish("health.synced", result)
        out: dict[str, Any] = {"window": window, **result, "mode": mode}
        if strength:
            out["strength"] = [{k: s[k] for k in ("activity_id", "day", "start", "real", "unlabeled")} for s in strength]
        return out

    async def _strength(self, client: Any, acts: list[dict[str, Any]], now: float) -> list[dict[str, Any]]:
        rows = [r for r in (self.strength.note(a, now, SETTLE_S) for a in acts) if r]
        fetch = getattr(client, "get_activity_exercise_sets", None)
        done: list[dict[str, Any]] = []
        if callable(fetch):
            want = {r["activity_id"]: r for r in rows if self.strength.wants_sets(r, now)}
            for r in self.strength.unpulled(MAX_SET_PULLS):  # older sessions still waiting for their sets
                want.setdefault(r["activity_id"], r)
            for row in sorted(want.values(), key=lambda r: -(r.get("started_at") or 0))[:MAX_SET_PULLS]:
                try:
                    payload = await asyncio.to_thread(fetch, row["activity_id"])
                except Exception as exc:  # noqa: BLE001
                    if garmin_error_kind(exc):
                        raise  # a 429 or a rejected sign-in: the whole round backs off
                    log.warning("Garmin sets for activity %s failed: %s", row["activity_id"], safe_error(exc))
                    continue
                done.append(self.strength.import_sets(row, payload, now))
        await self._announce(now)
        return done

    async def _announce(self, now: float) -> None:
        for row in self.strength.to_announce(now):
            self.strength.mark_announced(row["activity_id"], now)  # first, so a failed send never repeats
            text = self.strength.announcement(row)
            info = {"activity_id": row["activity_id"], "day": row["day"], "start": row["start"],
                    "sets": row["sets_real"], "unlabeled": row["sets_unlabeled"], "text": text}
            log.info("Garmin workout landed: %s", text)
            if self.bus is not None:
                await self.bus.publish("garmin.workout", info)
            if self.notifier is not None:
                try:  # on the HUD feed, not spoken and not pushed: news, not an interruption
                    await self.notifier.notify("workout", text, speak=False, ref={"activity_id": row["activity_id"]})
                except Exception:  # noqa: BLE001
                    log.exception("the workout notice failed")

    async def _failed(self, exc: BaseException, now: float) -> dict[str, Any]:
        kind = garmin_error_kind(exc) or "other"
        err = safe_error(exc)
        wait = 0.0
        n = int(self._backoff.get("n") or 0) + 1 if self._backoff.get("kind") == kind else 1
        if kind == "rate":
            wait = min(RATE_BASE_S * 2 ** (n - 1), RATE_CAP_S)
        elif kind == "auth":
            wait = min(AUTH_BASE_S * 2 ** (n - 1), AUTH_CAP_S)
            self._client = None  # a fresh sign-in is picked up on the next try
        else:
            self._plain_fails += 1
            if self._plain_fails >= OTHER_AFTER:
                wait = min(DAY_EVERY_S * 2 ** (self._plain_fails - OTHER_AFTER), OTHER_CAP_S)
                self._client = None  # a session that keeps failing gets rebuilt from the saved tokens
        until = now + wait if wait else 0.0
        if wait:
            self._backoff = {"kind": kind, "n": n, "until": until}
            self.db.set_setting(BACKOFF_KEY, json.dumps(self._backoff))
        log.warning("Garmin sync failed (%s)%s: %s", kind,
                    f", next try at {self._clock(until)}" if until else "", err)
        record: dict[str, Any] = {"at": time.time(), "ok": False, "error": err, "kind": kind}
        if until:
            record["retry_at"] = until
        self.db.set_setting(LAST_KEY, json.dumps(record))
        say = {"rate": "Garmin is rate-limiting Basil", "auth": "Garmin rejected Basil's saved sign-in"}.get(kind, err)
        if until:
            say += f"; the next try is at {self._clock(until)}."
        if kind == "auth" and n == 1 and self.notifier is not None:
            try:  # once per outage: only the user can sign in again, and nothing syncs until he does
                await self.notifier.notify("health", "Garmin stopped accepting Basil's saved sign-in, so sleep, "
                                           "workouts and lift sets aren't syncing. Sign in again under "
                                           "Settings, Garmin.", speak=False)
            except Exception:  # noqa: BLE001
                log.exception("the Garmin sign-in notice failed")
        return {"ok": False, "error": err, "kind": kind, "retry_at": until or None, "say": say}

    # ------------------------------------------------------------------ what doing_now and Systems show
    def _clock(self, ts: float) -> str:
        return datetime.fromtimestamp(ts, self.tz).strftime("%I:%M %p").lstrip("0")

    def status(self) -> dict[str, Any]:
        now = self._time()
        until = float(self._backoff.get("until") or 0)
        settling = self.strength.settling(now)
        if until > now:
            why = {"rate": "Garmin's rate limit", "auth": "the saved sign-in was rejected"}.get(
                self._backoff.get("kind"), "repeated failures")
            line = f"Garmin sync paused until {self._clock(until)} ({why})"
        elif settling:
            line = "Garmin: checking every 2 min while a new activity's details post"
        else:
            line = "Garmin sync every 10 min, hourly overnight"
        return {"line": line, "live": settling and until <= now, "backing_off_until": until if until > now else None,
                "next_at": self.next_at, "signed_in": self._client is not None}
