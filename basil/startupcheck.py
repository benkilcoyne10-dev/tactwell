"""Startup self-check: right after Basil boots, each outside piece he leans on is tried once for real.

Google (a calendar read), Garmin (the last sync), the voice (its account answers and it renders a word), hearing (Parakeet, or
Whisper, transcribes a second of silence), push (keys and phones subscribed) and the weather (one forecast fetch). Each comes back
OK, FAIL with the reason, or OFF when it isn't set up or a demo stands in (never a fake OK). The results go
to basil.log as one line each and are kept for Systems, so a broken piece shows the morning after a restart
instead of the first time the user needs it. Nothing is sent anywhere and nothing is changed.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from datetime import timedelta
from typing import Any, Awaitable, Callable

log = logging.getLogger(__name__)

KEY = "startup.check"
TIMEOUT_S = 25.0
GARMIN_STALE_H = 8  # the sync runs every 4 hours; two missed rounds is worth a FAIL


def _r(key: str, label: str, status: str, detail: str) -> dict[str, Any]:
    return {"key": key, "label": label, "status": status, "detail": detail[:160]}


async def check_google(basil: Any) -> dict[str, Any]:
    google = getattr(basil, "google", None)
    name = getattr(google, "name", "")
    if google is None or name != "google":
        return _r("google", "Google", "off", "demo calendar" if name == "fixture" else "not connected")
    now = basil.clock.now()
    events = await google.events(now, now + timedelta(days=1))
    return _r("google", "Google", "ok", f"calendar read, {len(events)} event{'s' if len(events) != 1 else ''} "
                                        "in the next day")


async def check_garmin(basil: Any) -> dict[str, Any]:
    try:
        last = json.loads(basil.db.get_setting("garmin.last_sync", "") or "null")
    except json.JSONDecodeError:
        last = None
    configured = getattr(basil, "garmin_configured", None)
    if callable(configured) and not configured():
        return _r("garmin", "Garmin", "off", "not signed in")
    if not isinstance(last, dict):
        return _r("garmin", "Garmin", "off", "no sync yet")
    hours = (time.time() - float(last.get("at") or 0)) / 3600
    if not last.get("ok"):
        return _r("garmin", "Garmin", "fail", f"last sync failed: {last.get('error') or 'unknown error'}")
    if hours > GARMIN_STALE_H:
        return _r("garmin", "Garmin", "fail", f"last good sync {hours:.0f} h ago")
    return _r("garmin", "Garmin", "ok", f"synced {hours * 60:.0f} min ago" if hours < 1 else f"synced {hours:.1f} h ago")


async def check_voice(basil: Any) -> dict[str, Any]:
    tts = getattr(basil, "tts", None)
    name = str(getattr(tts, "name", "") or "")
    if tts is None or name in ("", "browser"):
        return _r("voice", "Voice", "off", "the phone's own browser voice is used")
    backend = getattr(tts, "backend", None)
    if getattr(backend, "cloud", False) and hasattr(backend, "subscription"):
        # the test line is usually already kept on this PC, so ask the account itself (free)
        try:
            info = await backend.subscription()
        except Exception as exc:  # noqa: BLE001
            return _r("voice", "Voice", "fail", f"{name} didn't answer ({type(exc).__name__}); the backup voice stands in")
        if int(info.get("character_count", 0)) >= int(info.get("character_limit", 1)):
            return _r("voice", "Voice", "fail", f"{name} is out of credits; the backup voice stands in")
    tts.last_error = None
    speech = await tts.render("Systems check.")
    if getattr(speech, "audio", None) is None:
        return _r("voice", "Voice", "fail", f"{name} gave no audio; the browser voice stands in")
    if tts.last_error:  # the backup covered for it: heard, but not OK
        return _r("voice", "Voice", "fail", f"{name} failed, the backup voice stood in: {tts.last_error}")
    return _r("voice", "Voice", "ok", f"{name} rendered {len(speech.audio) // 1024} KB")


async def check_whisper(basil: Any) -> dict[str, Any]:
    stt = getattr(basil, "stt", None)
    if stt is None or type(stt).__name__ == "NullSTT":
        return _r("whisper", "Hearing", "off", "speech-to-text isn't set up")
    import numpy as np

    from .voice.audio import pcm_to_wav

    await stt.transcribe(pcm_to_wav(np.zeros(16000, dtype=np.float32)))
    if getattr(stt, "broken", ""):  # Parakeet didn't load: its backup heard the clip, and that's worth a look
        return _r("whisper", "Hearing", "fail", f"Parakeet didn't load ({stt.broken}); Whisper is listening instead")
    return _r("whisper", "Hearing", "ok", f"{type(stt).__name__} transcribed a test clip")


async def check_push(basil: Any) -> dict[str, Any]:
    push = getattr(basil, "push", None)
    if push is None:
        return _r("push", "Push", "off", "not set up")
    key = push.public_key()
    if not key:
        return _r("push", "Push", "fail", "no VAPID key")
    subs = len(push.subscriptions())
    if not subs:
        return _r("push", "Push", "off", "no phone subscribed yet")
    err = str(getattr(push, "last_error", "") or "")
    if err and float(getattr(push, "last_error_at", 0) or 0) > float(getattr(push, "last_ok", 0) or 0):
        return _r("push", "Push", "fail", f"{subs} subscribed, last send failed: {err}")
    return _r("push", "Push", "ok", f"keys ready, {subs} device{'s' if subs != 1 else ''} subscribed")


async def check_weather(basil: Any) -> dict[str, Any]:
    weather = getattr(basil, "weather", None)
    if weather is None or not getattr(weather, "enabled", False):
        return _r("weather", "Weather", "off", "no home coordinates set")
    data = await weather.get()
    if not data.get("available"):
        return _r("weather", "Weather", "fail", f"forecast unavailable: {data.get('reason') or 'no answer'}")
    now = data.get("now") or {}
    temp = now.get("temp_f")
    return _r("weather", "Weather", "ok", (f"{round(temp)}°F, {str(now.get('label') or '').lower()}"
                                           if temp is not None else "forecast fetched") + (" (cached)" if data.get("stale") else ""))


CHECKS: tuple[tuple[str, str, Callable[[Any], Awaitable[dict[str, Any]]]], ...] = (
    ("google", "Google", check_google), ("garmin", "Garmin", check_garmin),
    ("voice", "Voice", check_voice), ("whisper", "Hearing", check_whisper),
    ("push", "Push", check_push), ("weather", "Weather", check_weather),
)


async def run_startup_check(basil: Any, timeout_s: float = TIMEOUT_S) -> dict[str, Any]:
    """Try every piece at once (each with its own timeout), log a line each, and keep the report."""
    async def one(key: str, label: str, fn: Callable[[Any], Awaitable[dict[str, Any]]]) -> dict[str, Any]:
        try:
            return await asyncio.wait_for(fn(basil), timeout_s)
        except asyncio.TimeoutError:
            return _r(key, label, "fail", f"no answer in {timeout_s:.0f} s")
        except Exception as exc:  # noqa: BLE001
            return _r(key, label, "fail", f"{type(exc).__name__}: {exc}")

    checks = list(await asyncio.gather(*(one(k, label, fn) for k, label, fn in CHECKS)))
    for c in checks:
        (log.warning if c["status"] == "fail" else log.info)("startup check: %-15s %-4s %s", c["label"],
                                                            c["status"].upper(), c["detail"])
    failed = [c["label"] for c in checks if c["status"] == "fail"]
    report = {"at": basil.clock.now().isoformat(timespec="seconds"), "checks": checks,
              "status": "bad" if failed else "ok",
              "summary": (f"{', '.join(failed)} failed at startup." if failed
                          else f"{sum(c['status'] == 'ok' for c in checks)} of {len(checks)} OK at startup"
                               + (f"; {', '.join(c['label'] for c in checks if c['status'] == 'off')} off."
                                  if any(c["status"] == "off" for c in checks) else "."))}
    basil.db.set_setting(KEY, json.dumps(report))
    if getattr(basil, "bus", None) is not None:
        await basil.bus.publish("startup.checked", {"status": report["status"], "failed": failed})
    return report


def last_startup_check(db: Any) -> dict[str, Any] | None:
    try:
        data = json.loads(db.get_setting(KEY, "") or "null")
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None
