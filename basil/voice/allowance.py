"""The cloud voice's monthly allowance for Systems: what's used, and the day it would run out at the recent rate."""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from datetime import date, datetime
from typing import Any

log = logging.getLogger(__name__)

EVERY_S = 3600.0  # Systems polls every few seconds; the service is asked once an hour
CYCLE_DAYS = 30
# a short "it's done" line: what the local voice can say when credits are tight. Questions and long answers stay cloud.
ROUTINE = re.compile(r"(done|okay|ok|got it|right|certainly|of course|noted|stopped|paused|playing|resumed|skipped|"
                     r"skipping|cancelled|canceled|volume|timer|reminder|alarm|added|removed|saved|turned|turning|"
                     r"muted|unmuted|logged)\b", re.IGNORECASE)
ROUTINE_MAX = 90


def routine(text: str) -> bool:
    text = text.strip()
    return len(text) <= ROUTINE_MAX and "?" not in text and ROUTINE.match(text) is not None


def forecast(used: int, limit: int, reset_ts: float, samples: dict[str, int], today: date) -> dict[str, Any]:
    """samples is {iso day: credits used when first read that day}, this cycle's only. The rate is the last week's;
    with no earlier day on record yet, the whole cycle's average."""
    reset = datetime.fromtimestamp(reset_ts).date()
    old = [(date.fromisoformat(d), n) for d, n in samples.items() if 1 <= (today - date.fromisoformat(d)).days <= 7]
    if old:
        first, at = min(old)
        rate = max(0, used - at) / (today - first).days
    else:
        rate = used / max(1, CYCLE_DAYS - (reset - today).days)
    days = max(0, limit - used) / rate if rate else None
    runs_out = date.fromordinal(today.toordinal() + int(days)) if days is not None and days < 366 else None
    return {"used": used, "limit": limit, "per_day": round(rate), "resets": reset,
            "runs_out": runs_out if runs_out is not None and runs_out < reset else None}


def resets_on(db: Any) -> date | None:
    """The renewal day last read from the voice service; no network."""
    try:
        return datetime.fromtimestamp(float(json.loads(db.get_setting("cloud_voice_usage"))["reset"])).date()
    except (TypeError, ValueError, KeyError, OverflowError, OSError):
        return None


def describe(f: dict[str, Any], per_char: float | None) -> dict[str, Any]:
    day = lambda d: f"{d:%b} {d.day}"  # noqa: E731
    detail = f"{f['used']:,} of {f['limit']:,} credits · {f['per_day']:,} a day · renews {day(f['resets'])}"
    if per_char is not None:
        detail += f" · {per_char:.2f} a character"
    line = {"name": "Voice credits", "ok": f["runs_out"] is None, "detail": detail}
    if f["runs_out"] is not None:
        line["error"] = f"runs out about {day(f['runs_out'])}, renews {day(f['resets'])}"
    return line


async def usage(tts: Any, db: Any) -> dict[str, Any] | None:
    """This cycle's forecast. None without a cloud voice, or when the service won't say."""
    backend = getattr(tts, "backend", None)
    if not getattr(backend, "cloud", False) or not hasattr(backend, "subscription"):
        return None
    cached = getattr(backend, "_sub", None)
    if cached is None or time.monotonic() - cached[0] >= EVERY_S:
        try:
            cached = (time.monotonic(), await backend.subscription())
        except Exception as exc:  # noqa: BLE001 - offline or a key without that permission: no line
            log.debug("cloud voice usage unreadable: %s", exc)
            cached = (time.monotonic(), None)
        backend._sub = cached
    info = cached[1]
    if not info:
        return None
    used, limit = int(info["character_count"]), int(info["character_limit"])
    reset_ts = float(info["next_character_count_reset_unix"])
    today = date.today()
    try:
        saved = json.loads(db.get_setting("cloud_voice_usage") or "{}")
    except ValueError:
        saved = {}
    samples = saved.get("days", {}) if saved.get("reset") == reset_ts else {}
    if str(today) not in samples:
        samples = dict(sorted({**samples, str(today): used}.items())[-8:])
        db.set_setting("cloud_voice_usage", json.dumps({"reset": reset_ts, "days": samples}))
    return forecast(used, limit, reset_ts, samples, today)


async def systems_line(tts: Any, db: Any) -> dict[str, Any] | None:
    f = await usage(tts, db)
    if f is None:
        return None
    backend = tts.backend
    line = describe(f, backend.credits / backend.chars if backend.chars else None)
    if f["runs_out"] is not None and getattr(tts, "saver", None) is not None and tts.has_local():
        line["detail"] += " · short confirmations use the local voice"
    return line


class CreditSaver:
    """True while the allowance would run out before it renews. Asked on every line, so it never waits: a stale
    answer is returned at once and refreshed behind it."""

    def __init__(self, tts: Any, db: Any) -> None:
        self.tts, self.db = tts, db
        self.on = False
        self._at = float("-inf")
        self.task: asyncio.Task | None = None

    def __call__(self) -> bool:
        if time.monotonic() - self._at >= EVERY_S:
            self._at = time.monotonic()
            self.task = asyncio.create_task(self._refresh())
        return self.on

    async def _refresh(self) -> None:
        try:
            f = await usage(self.tts, self.db)
            self.on = bool(f and f["runs_out"])
        except Exception:  # noqa: BLE001 - unknown means keep the cloud voice
            log.debug("cloud voice usage check failed", exc_info=True)
