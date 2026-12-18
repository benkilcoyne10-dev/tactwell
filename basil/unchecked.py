"""Checks that couldn't run: when a source Basil relies on is failing or stale, the checks it feeds didn't
really happen. Saying so keeps a quiet Basil from passing for an all-clear.

Built from the service map's nodes (real heartbeats, no network). A source that was never set up (no Garmin
sign-in, the simulator, a demo calendar) isn't listed: that isn't a check that failed, it's one the user hasn't
turned on. A source that was set up and then stopped working is.
"""
from __future__ import annotations

import time
from typing import Any

# service → what Basil couldn't check without it
FEEDS = {
    "garmin": "recovery and sleep",
    "google": "mail and calendar heads-up",
    "house": "locks, garage and house alerts",
    "brain": "the model's read on your day",
}
NOT_SET_UP = ("never synced", "not connected", "demo calendar", "simulator", "no model yet")


def _ago(ts: float | None, now: float) -> str:
    if not ts:
        return ""
    h = (now - float(ts)) / 3600
    if h < 1:
        return "under an hour ago"
    if h < 36:
        return f"{int(h)} h ago"
    return f"{int(h / 24)} days ago"


def not_checked(nodes: list[dict[str, Any]], now: float | None = None) -> list[dict[str, Any]]:
    now = time.time() if now is None else now
    out: list[dict[str, Any]] = []
    for n in nodes:
        what = FEEDS.get(n.get("key", ""))
        detail = str(n.get("detail") or "")
        if not what or n.get("status") == "green" or any(detail.startswith(s) for s in NOT_SET_UP):
            continue
        failing = n.get("status") == "red" or detail in ("sync failed", "not signed in", "last try failed",
                                                         "mail scan failed", "check failed")
        stale = detail in ("sync is stale", "no recent mail scan")
        if not (failing or stale):
            continue  # amber for "idle" (no house changes lately, a quiet day) isn't a missed check
        last = _ago(n.get("last_ok"), now)
        why = f"{n.get('label')} {detail}" + (f", last worked {last}" if last else "")
        out.append({"key": n["key"], "checks": what, "why": why, "error": str(n.get("error") or "")[:160]})
    return out


def clause(items: list[dict[str, Any]]) -> str:
    """One clause for the morning brief, or '' when everything ran."""
    if not items:
        return ""
    return "Not checked: " + "; ".join(f"{i['checks']} ({i['why']})" for i in items) + "."
