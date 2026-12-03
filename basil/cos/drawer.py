"""The notification drawer: every notice Basil gave or held, grouped by day and then by kind, each kind with
the screen it deep-links to. Repeats of the same text on the same day fold into one line with a count.
Simulator notices are labelled as such so demo data never passes as real.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

# kind → (label, the HUD tab or section a tap opens). Unknown kinds fall back to their own name and Today.
KINDS: dict[str, tuple[str, str]] = {
    "checkin": ("Check-ins", "Inbox"),
    "reminder": ("Reminders", "Open loops"),
    "heads_up": ("Heads-up", "Today"),
    "headsup": ("Heads-up", "Today"),
    "evening": ("Evening look-ahead", "Today"),
    "briefing": ("Briefing", "Today"),
    "package": ("Packages", "Today"),
    "flight": ("Flights", "Today"),
    "focus": ("Focus", "Today"),
    "note": ("Notes", "Today"),
    "anomaly": ("House", "Home"),
    "alarm": ("House", "Home"),
    "presence": ("Coming and going", "Home"),
    "budget": ("Spend", "Basil"),
    "scout": ("GitHub scout", "Tasks"),
    "review": ("Weekly review", "Fresh start"),
    "simulator": ("Simulator (demo, not real)", "Home"),
}


def kind_info(kind: str) -> tuple[str, str]:
    if kind in KINDS:
        return KINDS[kind]
    return (kind.replace("_", " ").capitalize() or "Other", "Today")


def day_label(day: datetime, today: datetime) -> str:
    delta = (today.date() - day.date()).days
    if delta == 0:
        return "Today"
    if delta == 1:
        return "Yesterday"
    if 1 < delta < 7:
        return day.strftime("%A")
    return f"{day.strftime('%a %b')} {day.day}"


def build_drawer(rows: list[dict[str, Any]], now: datetime, days: int = 7) -> dict[str, Any]:
    """Group notification rows (newest first or any order) into days → kinds → items."""
    tz = now.tzinfo
    cutoff = (now - timedelta(days=days)).timestamp()
    by_day: dict[str, dict[str, Any]] = {}
    unseen = 0
    for r in sorted(rows, key=lambda x: (float(x.get("ts") or 0), int(x.get("id") or 0)), reverse=True):
        ts = float(r.get("ts") or 0)
        if ts < cutoff:
            continue
        moment = datetime.fromtimestamp(ts, tz)
        key = moment.date().isoformat()
        day = by_day.setdefault(key, {"key": key, "label": day_label(moment, now), "unseen": 0, "ids": [],
                                      "groups": {}})
        kind = str(r.get("kind") or "other")
        label, tab = kind_info(kind)
        group = day["groups"].setdefault(label, {"kind": kind, "label": label, "tab": tab, "items": []})
        seen = bool(r.get("seen"))
        text = str(r.get("text") or "")
        same = next((i for i in group["items"] if i["text"] == text), None)
        if same is not None:  # the same line twice in a day: one row with a count
            same["count"] += 1
            same["ids"].append(int(r["id"]))
            same["seen"] = same["seen"] and seen
        else:
            group["items"].append({"id": int(r["id"]), "ids": [int(r["id"])], "text": text, "ts": ts,
                                   "time": moment.strftime("%I:%M %p").lstrip("0"), "seen": seen,
                                   "held": bool(r.get("held_for_quiet")), "spoken": bool(r.get("spoken")),
                                   "count": 1})
        day["ids"].append(int(r["id"]))
        if not seen:
            day["unseen"] += 1
            unseen += 1
    out_days = []
    for key in sorted(by_day, reverse=True):
        day = by_day[key]
        groups = list(day["groups"].values())
        # within a day, groups with something unseen come first, then the most recent
        groups.sort(key=lambda g: (not any(not i["seen"] for i in g["items"]), -max(i["ts"] for i in g["items"])))
        out_days.append({**day, "groups": groups})
    return {"unseen": unseen, "days": out_days}
