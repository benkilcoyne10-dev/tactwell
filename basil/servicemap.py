"""The live service map on Systems: each of Basil's services in green, amber or red with its last success.

Green means it worked recently, amber means it's idle, stale, a demo or not set up, red means its most recent
attempt failed. Every time comes from something that really happened: bus events (a brain turn finished,
Basil spoke, a device changed in Home Assistant), the inbox's last mail scan, the Garmin sync record, push
deliveries and the overnight changelog. Nothing here makes a network call, so the map is cheap to poll.
Beats are kept in the settings table, so a restart doesn't wipe "last worked" back to never.
"""
from __future__ import annotations

import json
import logging
import time
from typing import Any, Callable

log = logging.getLogger(__name__)

KEY = "hb."  # settings prefix: hb.<service> = {"ok_at", "err_at", "err"}
WRITE_EVERY_S = 30.0  # successes are persisted at most this often per service (errors always are)
RECENT_FAIL_S = 3600.0  # a failure newer than the last success counts as red for an hour, then amber

SERVICES = [("brain", "Brain"), ("voice", "Voice"), ("google", "Google"), ("garmin", "Garmin"),
            ("house", "Home Assistant"), ("push", "Push"), ("overnight", "Overnight runs")]


class Heartbeats:
    """Records the last success and failure of each service, from the event bus and direct calls."""

    def __init__(self, db: Any, time_fn: Callable[[], float] = time.time) -> None:
        self.db, self._time = db, time_fn
        self._cache: dict[str, dict[str, Any]] = {}
        self._written: dict[str, float] = {}

    def get(self, key: str) -> dict[str, Any]:
        if key not in self._cache:
            try:
                self._cache[key] = json.loads(self.db.get_setting(KEY + key, "") or "{}")
            except (ValueError, TypeError):
                self._cache[key] = {}
        return self._cache[key]

    def _save(self, key: str) -> None:
        self._written[key] = self._time()
        self.db.set_setting(KEY + key, json.dumps(self._cache[key]))

    def ok(self, key: str) -> None:
        beat = self.get(key)
        beat["ok_at"] = self._time()
        if self._time() - self._written.get(key, 0.0) >= WRITE_EVERY_S or beat.get("err_at", 0) > beat.get("saved_ok", 0):
            beat["saved_ok"] = beat["ok_at"]
            self._save(key)

    def fail(self, key: str, error: str) -> None:
        beat = self.get(key)
        beat["err_at"], beat["err"] = self._time(), " ".join(str(error).split())[:160]
        self._save(key)

    def attach(self, bus: Any, simulated_house: bool = False) -> list[Callable[[], None]]:
        async def brain_done(event: Any) -> None:
            self.ok("brain")

        async def brain_error(event: Any) -> None:
            self.fail("brain", (event.data or {}).get("error", "turn failed"))

        async def voice_say(event: Any) -> None:
            if (event.data or {}).get("has_audio"):
                self.ok("voice")

        async def voice_error(event: Any) -> None:
            self.fail("voice", (event.data or {}).get("error", "voice failed"))

        async def episode(event: Any) -> None:  # the briefing episode rendered in Basil's voice
            self.ok("voice")

        async def device(event: Any) -> None:  # only Home Assistant's own changes prove it's alive
            if not simulated_house and (event.data or {}).get("source") not in ("simulator", "scenario"):
                self.ok("house")

        return [bus.subscribe("brain.done", brain_done), bus.subscribe("brain.error", brain_error),
                bus.subscribe("voice.say", voice_say), bus.subscribe("voice.error", voice_error),
                bus.subscribe("briefing.audio", episode), bus.subscribe("device.changed", device)]


def _node(key: str, label: str, status: str, detail: str, last_ok: float | None = None,
          error: str = "") -> dict[str, Any]:
    return {"key": key, "label": label, "status": status, "detail": detail, "last_ok": last_ok, "error": error}


def _from_beat(key: str, label: str, beat: dict[str, Any], now: float, fresh_s: float, idle: str) -> dict[str, Any]:
    ok_at, err_at = beat.get("ok_at"), beat.get("err_at")
    if err_at and (not ok_at or err_at > ok_at):
        status = "red" if now - err_at < RECENT_FAIL_S else "amber"
        return _node(key, label, status, "last try failed", ok_at, beat.get("err", ""))
    if ok_at and now - ok_at <= fresh_s:
        return _node(key, label, "green", "working", ok_at)
    return _node(key, label, "amber" if ok_at else "green", idle if ok_at else "ready", ok_at)


def _brain(basil: Any, beats: Heartbeats, now: float) -> dict[str, Any]:
    if not basil.brain.available:
        # no key is not a fault: the model on this PC answers, or setup hasn't got to the model yet
        if getattr(basil.brain, "mode", lambda: "claude")() == "local":
            return _node("brain", "Brain", "green", "on this PC")
        return _node("brain", "Brain", "amber", "no model yet")
    n = _from_beat("brain", "Brain", beats.get("brain"), now, 24 * 3600, "quiet today")
    n["detail"] = basil.settings.model if n["status"] == "green" else n["detail"]
    return n


def _voice(basil: Any, beats: Heartbeats, now: float) -> dict[str, Any]:
    tts = getattr(basil.tts, "name", "") or type(basil.tts).__name__
    if tts == "browser":
        return _node("voice", "Voice", "amber", "browser voice only", beats.get("voice").get("ok_at"))
    n = _from_beat("voice", "Voice", beats.get("voice"), now, 24 * 3600, "quiet today")
    if n["status"] == "green":
        n["detail"] = tts if n["last_ok"] else f"{tts} · ready"
    return n


def _google(basil: Any, now: float) -> dict[str, Any]:
    name = getattr(basil.google, "name", None)
    if name == "fixture":
        return _node("google", "Google", "amber", "demo calendar")
    if name != "google":
        return _node("google", "Google", "amber", "not connected")
    inbox = basil.inbox
    last = float(getattr(inbox, "last_scan", 0) or basil.db.get_setting("inbox.last_scan", "0") or 0) or None
    err = str(getattr(inbox, "last_error", "") or "")
    if err:
        return _node("google", "Google", "red", "mail scan failed", last, err[:160])
    if last and now - last <= 2 * 3600:
        return _node("google", "Google", "green", "Calendar · Gmail", last)
    return _node("google", "Google", "amber", "no recent mail scan", last)


def _garmin(basil: Any, now: float) -> dict[str, Any]:
    try:
        rec = json.loads(basil.db.get_setting("garmin.last_sync", "") or "{}")
    except ValueError:
        rec = {}
    row = basil.db.one("SELECT MAX(updated_at) AS t FROM health_daily WHERE source='garmin'")
    last_ok = (row["t"] if row else None) or (rec.get("at") if rec.get("ok") else None)
    if not rec:
        return _node("garmin", "Garmin", "amber", "never synced", last_ok)
    if not rec.get("ok"):
        status = "amber" if rec.get("error") == "not signed in" else "red"
        return _node("garmin", "Garmin", status, "sync failed" if status == "red" else "not signed in",
                     last_ok, str(rec.get("error") or "")[:160])
    fresh = last_ok and now - float(last_ok) <= 26 * 3600
    return _node("garmin", "Garmin", "green" if fresh else "amber", "synced" if fresh else "sync is stale", last_ok)


def _house(basil: Any, beats: Heartbeats, now: float) -> dict[str, Any]:
    if getattr(basil.hardware, "mode", "") == "off":
        return _node("house", "Home Assistant", "amber", "off until the Green is set up at the new place")
    if basil.hardware.simulated:
        return _node("house", "Home Assistant", "amber", "simulator (Green not set up)")
    return _from_beat("house", "Home Assistant", beats.get("house"), now, 6 * 3600, "no changes lately")


def _push(basil: Any, now: float) -> dict[str, Any]:
    n = len(basil.push.subscriptions())
    last_ok = getattr(basil.push, "last_ok", None)
    err = getattr(basil.push, "last_error", "")
    if not n:
        return _node("push", "Push", "amber", "no phone subscribed", last_ok)
    if err and (not last_ok or getattr(basil.push, "last_error_at", 0) > last_ok):
        return _node("push", "Push", "red", "last delivery failed", last_ok, err)
    return _node("push", "Push", "green", f"{n} device{'s' if n != 1 else ''}", last_ok)


def _overnight(basil: Any, now: float) -> dict[str, Any]:
    from datetime import datetime

    runs = basil.roadmap.runs(limit=1)
    if not runs:
        return _node("overnight", "Overnight runs", "amber", "no runs logged")
    r = runs[0]
    try:
        at = datetime.strptime(r["at"], "%Y-%m-%d %H:%M").timestamp()
    except (KeyError, ValueError):
        at = None
    if r.get("result") == "failed":
        return _node("overnight", "Overnight runs", "red", f"last: {r.get('name', '')} failed", None)
    fresh = at is not None and now - at <= 26 * 3600
    return _node("overnight", "Overnight runs", "green" if fresh else "amber",
                 f"last: {r.get('name', '')}"[:60], at)


def service_map(basil: Any, beats: Heartbeats, now: float | None = None) -> list[dict[str, Any]]:
    """The map's nodes, in display order. A check that throws shows red "check failed" instead of hiding."""
    now = time.time() if now is None else now
    checks: dict[str, Callable[[], dict[str, Any]]] = {
        "brain": lambda: _brain(basil, beats, now), "voice": lambda: _voice(basil, beats, now),
        "google": lambda: _google(basil, now), "garmin": lambda: _garmin(basil, now),
        "house": lambda: _house(basil, beats, now), "push": lambda: _push(basil, now),
        "overnight": lambda: _overnight(basil, now)}
    out = []
    for key, label in SERVICES:
        try:
            out.append(checks[key]())
        except Exception as exc:  # noqa: BLE001
            log.exception("service map check %s failed", key)
            out.append(_node(key, label, "red", "check failed", None, f"{type(exc).__name__}"))
    return out
