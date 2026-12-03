"""The attention queue: only what needs the user right now, for the wall display.

Four sources, nothing else: actions waiting on his yes, open loops that are due or overdue, key dates
within three days, and packages that are late or delayed. Each item carries at most one safe one-tap
action. A pending confirmation never gets a one-tap *confirm* here: a wall tablet is not a place to
unlock a door or open the garage, so the tap either cancels it or opens the chat, where the normal
confirmation gate (PIN, separate turn, person-only sources) applies.
"""
from __future__ import annotations

from datetime import date
from typing import Any

KEYDATE_DAYS = 3
LOOP_AHEAD_DAYS = 1


def _days(text: str, today: date) -> int | None:
    try:
        return (date.fromisoformat(str(text)[:10]) - today).days
    except ValueError:
        return None


def _when(days: int) -> str:
    if days < -1:
        return f"{-days} days past date"
    if days == -1:
        return "due yesterday"
    if days == 0:
        return "today"
    if days == 1:
        return "tomorrow"
    return f"in {days} days"


def build_queue(*, pending: list[dict[str, Any]], loops: list[dict[str, Any]], keydates: list[dict[str, Any]],
                packages: list[dict[str, Any]], today: date) -> list[dict[str, Any]]:
    """Merge the sources into one list, most pressing first. Items: key, kind, icon, title, detail, tone,
    rank, and `action` ({label, method, path}) or `open` (a HUD link) for the tap."""
    out: list[dict[str, Any]] = []
    for p in pending:
        out.append({"key": f"confirm:{p['id']}", "kind": "confirmation", "icon": "shield",
                    "title": str(p.get("description") or p.get("kind") or "Waiting for your yes"),
                    "detail": "Waiting for your yes · confirm it in chat", "tone": "warn", "rank": 0,
                    "open": "?chat", "action": {"label": "Cancel", "method": "POST",
                                                 "path": f"/api/confirmations/{p['id']}/cancel"}})
    for lp in loops:
        left = _days(lp.get("due") or "", today)
        if left is None or left > LOOP_AHEAD_DAYS:
            continue
        who = str(lp.get("who") or "").strip()
        owed = lp.get("direction") == "owed_to_me"
        detail = (f"{who} owes you · " if owed and who else f"for {who} · " if who else "") + _when(left)
        out.append({"key": f"loop:{lp['id']}", "kind": "loop", "icon": "tasks", "title": str(lp.get("what") or ""),
                    "detail": detail, "tone": "warn" if left < 0 else "", "rank": 1 if left <= 0 else 4,
                    "action": {"label": "Done", "method": "POST", "path": f"/api/loops/{lp['id']}/close"}})
    for k in keydates:
        left = k.get("days_left")
        if not isinstance(left, int) or not 0 <= left <= KEYDATE_DAYS:
            continue
        detail = _when(left) + (f" · {k['time']}" if k.get("time") else "")
        out.append({"key": f"date:{k.get('date')}:{k.get('title')}", "kind": "keydate", "icon": "calendar",
                    "title": str(k.get("title") or ""), "detail": detail, "tone": "warn" if left <= 1 else "",
                    "rank": 2, "open": "?tab=Today"})
    for pk in packages:
        if pk.get("tone") != "warn":
            continue
        out.append({"key": f"package:{pk['id']}", "kind": "package", "icon": "package",
                    "title": str(pk.get("label") or pk.get("item") or "A package"), "detail": str(pk.get("when") or "Late"),
                    "tone": "warn", "rank": 3,
                    "action": {"label": "Dismiss", "method": "POST", "path": f"/api/packages/{pk['id']}/dismiss"}})
    out.sort(key=lambda i: i["rank"])
    return out
