"""Since you left: opening the HUD after 4+ hours away shows one line of what changed, not a full briefing.

Each HUD (phone, laptop, wall display) reports itself while it's visible: on load, when the tab comes back,
and every few minutes while open. When a device comes back after AWAY_S or more, the reply carries one line
built from the "What did I miss?" data since that device last looked: replies the user was waiting on, packages
whose status moved, mail with a step, plan changes, notices. Nothing is marked seen, so the full digest is
still one tap away. Nothing changed means no line at all. The wall display stays open, so it never gets one.
"""
from __future__ import annotations

import json
import re
import time
from typing import Any, Callable

AWAY_S = 4 * 3600
KEY = "sinceleft.devices"
MAX_LINE = 180
_DEVICE = re.compile(r"[^a-zA-Z0-9_-]")


def _ago(seconds: float) -> str:
    hours = seconds / 3600
    if hours < 24:
        return f"{round(hours)} h ago"
    days = round(hours / 24)
    return f"{days} day{'s' if days != 1 else ''} ago"


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def one_line(groups: list[dict[str, Any]], away_s: float) -> str:
    """'Since you left 6 h ago: Dana replied · Home Assistant Green: shipped · 2 emails with a step.'"""
    by = {g["key"]: g["items"] for g in groups}
    bits: list[str] = []
    for item in by.get("replies", [])[:2]:
        bits.append(f"{item['text'].split(':')[0]} replied")
    if len(by.get("replies", [])) > 2:
        bits.append(f"{len(by['replies']) - 2} more replies")
    pk = by.get("packages", [])
    bits += [p["text"] for p in pk[:2]] + ([f"{len(pk) - 2} more packages"] if len(pk) > 2 else [])
    if by.get("mail"):
        bits.append(_plural(len(by["mail"]), "email") + " with a step")
    plan = by.get("plan", [])
    if len(plan) == 1:
        bits.append(plan[0]["text"])
    elif plan:
        bits.append(_plural(len(plan), "plan change"))
    if by.get("notices"):
        bits.append(_plural(len(by["notices"]), "notice"))
    if not bits:
        return ""
    head = f"Since you left {_ago(away_s)}: "
    line = head
    for i, bit in enumerate(bits):
        nxt = line + (" · " if i else "") + bit
        if len(nxt) > MAX_LINE and i:
            line += f" · +{len(bits) - i} more"
            break
        line = nxt
    return line + "."


class SinceLeft:
    def __init__(self, db: Any, missed: Any, time_fn: Callable[[], float] = time.time) -> None:
        self.db = db
        self.missed = missed
        self._time = time_fn

    def _devices(self) -> dict[str, float]:
        try:
            data = json.loads(self.db.get_setting(KEY, "{}") or "{}")
        except json.JSONDecodeError:
            return {}
        return {str(k): float(v) for k, v in data.items() if isinstance(v, (int, float))} if isinstance(data, dict) else {}

    def seen(self, device: str) -> dict[str, Any]:
        """Device is looking now. Returns the away time and, after 4+ hours with something new, the line."""
        device = _DEVICE.sub("", str(device or ""))[:40] or "hud"
        now = self._time()
        devices = self._devices()
        last = devices.get(device)
        devices[device] = now
        cutoff = now - 30 * 86400  # forget devices not seen in a month
        self.db.set_setting(KEY, json.dumps({k: v for k, v in devices.items() if v >= cutoff}))
        away = now - last if last else 0.0
        if last is None or away < AWAY_S:
            return {"away_s": round(away), "line": "", "count": 0}
        digest = self.missed.digest(since=last)
        return {"away_s": round(away), "line": one_line(digest["groups"], away), "count": digest["count"]}
