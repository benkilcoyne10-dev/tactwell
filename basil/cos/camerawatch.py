"""A Frigate camera sending no video for 2 minutes is named once, and once when it's back. Read-only.

A dead porch camera otherwise looks the same as a quiet porch.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Any

import aiohttp

KEY = "camerawatch.down"
DEAD = timedelta(minutes=2)


def _item(what: str, camera: str, since: datetime, text: str, short: str) -> dict[str, Any]:
    return {"key": f"camera:{what}:{camera}:{since.isoformat()}", "kind": "house", "icon": "home", "tone": "glow",
            "text": text, "short": short, "urgent": False, "rank": 5, "say": f"Heads up: {text}"}


def _at(when: datetime, now: datetime) -> str:
    clock = f"{when:%I:%M %p}".lstrip("0")
    return clock if when.date() == now.date() else f"{clock} on {when:%A}"


def watch(seen: dict[str, Any], stats: dict[str, Any], now: datetime) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """``seen`` is ``{camera: {"since": iso, "back": iso or None}}``; returns the new one and what to say."""
    out: dict[str, Any] = {}
    items: list[dict[str, Any]] = []
    for camera, numbers in (stats.get("cameras") or {}).items():
        fps = numbers.get("camera_fps") if isinstance(numbers, dict) else None
        if not isinstance(fps, (int, float)):
            continue
        old = seen.get(camera)
        since = datetime.fromisoformat(old["since"]) if old else now
        back = datetime.fromisoformat(old["back"]) if old and old.get("back") else None
        if fps <= 0:
            if back:  # dropped again: a new outage
                since, back = now, None
            out[camera] = {"since": since.isoformat(), "back": None}
        elif old and (back or now - since >= DEAD):  # a shorter gap was never mentioned, so neither is its end
            back = back or now
            if back.date() == now.date():
                out[camera] = {"since": since.isoformat(), "back": back.isoformat()}
        name = camera.replace("_", " ")
        if fps <= 0 and now - since >= DEAD:
            items.append(_item("down", camera, since, f"The {name} camera has sent no video since {_at(since, now)}.",
                               "A camera dropped"))
        elif fps > 0 and camera in out:
            items.append(_item("back", camera, since, f"The {name} camera is sending video again, "
                               f"as of {_at(back, now)}.", "A camera is back"))
    return out, items


SLOW_MS = 50


def stats_line(stats: dict[str, Any]) -> dict[str, Any]:
    """Frigate's /api/stats as one Systems row: detector speed, each camera's frame rate, CPU. Amber when a detector
    takes over 50 ms a frame or a camera is skipping frames."""
    def num(v: Any) -> float | None:
        try:
            return float(v)
        except (TypeError, ValueError):
            return None

    def part(key: str) -> dict[str, Any]:
        return {k: v for k, v in (stats.get(key) or {}).items() if isinstance(v, dict)}

    parts, wrong = [], []
    for name, d in part("detectors").items():
        ms = num(d.get("inference_speed"))
        if ms is not None:
            parts.append(f"{name} {ms:.0f} ms")
            if ms > SLOW_MS:
                wrong.append(f"detection is slow ({name} {ms:.0f} ms)")
    for camera, d in part("cameras").items():
        fps, skipped = num(d.get("camera_fps")), num(d.get("skipped_fps"))
        name = camera.replace("_", " ")
        if fps is not None:
            parts.append(f"{name} {fps:.0f} fps")
        if skipped:
            wrong.append(f"{name} is skipping {skipped:g} frames a second")
    cpu = num(part("cpu_usages").get("frigate.full_system", {}).get("cpu"))
    if cpu is not None:
        parts.append(f"CPU {cpu:.0f}%")
    detail = " · ".join(parts) or "no numbers yet"
    return {"name": "Frigate", "ok": not wrong, "detail": detail, **({"error": "; ".join(wrong)} if wrong else {})}


class CameraWatch:
    def __init__(self, db: Any, settings: Any) -> None:
        self.db, self.settings = db, settings

    async def _stats(self) -> dict[str, Any]:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=5)) as session:
            async with session.get(f"{self.settings.frigate_url}/api/stats") as resp:
                resp.raise_for_status()
                return await resp.json()

    async def systems_line(self) -> dict[str, Any]:
        try:
            return stats_line(await self._stats())
        except Exception:  # noqa: BLE001 - unreachable, timed out or not JSON: the row says so
            return {"name": "Frigate", "ok": False, "detail": "", "error": "Frigate didn't answer"}

    async def heads_up(self, now: datetime) -> list[dict[str, Any]]:
        if not self.settings.frigate_url:
            return []
        stats = await self._stats()
        try:
            seen = json.loads(self.db.get_setting(KEY, "") or "{}")
        except ValueError:
            seen = {}
        seen, items = watch(seen, stats, now)
        self.db.set_setting(KEY, json.dumps(seen))
        return items
