"""Mission momentum: is each mission speeding up or slowing down?

Three things are compared, the last 7 days against the 7 before: the metric's movement (from the daily readings),
the inputs logged (cos/leading) and the focus hours credited to the mission. Each votes up or down; the sum is the
arrow. The number beside it is the metric's 7-day movement as a share of the pace its deadline (or weekly target)
needs; with no needed pace there is no number, and with nothing to compare there is no arrow. Plain code.
"""
from __future__ import annotations

import json
import logging
from datetime import date, datetime, timedelta
from typing import Any

from .missionhours import classify

log = logging.getLogger(__name__)
KEY = "missions.momentum"  # {mission: {"dir": last up/down arrow, "turned": the day it changed}}
ARROWS = {"up": "↑", "down": "↓", "flat": "→"}


def _sign(x: float) -> int:
    return (x > 1e-9) - (x < -1e-9)


def reading_at(samples: dict[str, float], day: date) -> float | None:
    """The latest daily reading on or before ``day``; None when readings don't go back that far."""
    key = day.isoformat()
    older = [k for k in samples if k <= key]
    return float(samples[max(older)]) if older else None


def score(row: dict[str, Any], samples: dict[str, float], inputs: list[dict[str, Any]],
          minutes: tuple[int, int], today: date) -> dict[str, Any] | None:
    """{"dir", "chip", "pct", "line"} for one mission row, or None when two weeks can't be compared."""
    votes: list[int] = []
    bits: list[str] = []
    pct = None
    unit = str(row.get("unit") or "")
    value, week_ago = row.get("value"), reading_at(samples, today - timedelta(days=7))
    if value is not None and week_ago is not None:
        two_ago = reading_at(samples, today - timedelta(days=14))
        if row.get("kind") != "rate" and two_ago is not None and week_ago < two_ago:
            two_ago = None  # the list was rebuilt in between: the two weeks don't measure the same thing
        if row.get("kind") == "rate":  # the reading is already a 7-day count
            votes.append(_sign(value - week_ago))
            bits.append(f"{value:g} {unit} this week, {week_ago:g} the week before")
            if row.get("target"):
                pct = value / float(row["target"])
        else:
            moved = value - week_ago
            need = float((row.get("pace") or {}).get("need_per_day") or 0) * 7
            if need > 0:
                pct = moved / need
            if two_ago is not None:
                votes.append(_sign(moved - (week_ago - two_ago)))
                bits.append(f"{moved:+g} {unit} in 7 days, {week_ago - two_ago:+g} the 7 before")
            elif need > 0:
                bits.append(f"{moved:+g} {unit} in 7 days")
    changed = [i for i in inputs if i.get("week") or i.get("last")]
    if changed:
        votes.append(_sign(sum(_sign(i["week"] - i["last"]) for i in changed)))
        top = max(changed, key=lambda i: abs(_sign(i["week"] - i["last"])))
        bits.append(f"{top['name']} {top['week']:,}, {top['last']:,} the week before")
    this, last = minutes
    if this or last:
        votes.append(_sign(this - last))
        bits.append(f"{this / 60:.1f} focus hours, {last / 60:.1f} the week before")
    if not votes:
        return None
    total = _sign(sum(votes))
    direction = "up" if total > 0 else "down" if total < 0 else "flat"
    percent = None if pct is None or pct > 3 else max(0, round(pct * 100))  # "714%" says nothing
    head = f"Momentum {'level' if direction == 'flat' else direction}"
    if percent is not None:
        head += f", {percent}% of the pace needed"
    chip = ARROWS[direction] + ("" if percent is None else f" {percent}%")  # what the card shows
    return {"dir": direction, "chip": chip, "pct": percent, "line": f"{head}: {'; '.join(bits)}."}


class Momentum:
    def __init__(self, db: Any, clock: Any, leading: Any = None, focus: Any = None) -> None:
        self.db, self.clock, self.leading, self.focus = db, clock, leading, focus

    def _inputs(self) -> dict[str, list[dict[str, Any]]]:
        if self.leading is None:
            return {}
        try:
            return {m["mission"]: m["indicators"] for m in self.leading.view()["missions"]}
        except Exception:  # noqa: BLE001 - the metric and the hours still count
            log.debug("momentum: inputs failed", exc_info=True)
            return {}

    def _minutes(self, missions: list[dict[str, Any]], today: date) -> dict[str, list[int]]:
        """Focus minutes per mission as [last 7 days, the 7 before]."""
        out: dict[str, list[int]] = {}
        if self.focus is None:
            return out
        try:
            blocks = self.focus.history(days=14).get("blocks", [])
        except Exception:  # noqa: BLE001
            log.debug("momentum: focus history failed", exc_info=True)
            return out
        for b in blocks:
            try:
                ago = (today - datetime.fromisoformat(str(b["start"])).date()).days
            except (KeyError, ValueError):
                continue
            mid = classify(f"{b.get('label', '')} {b.get('done', '')}", missions)
            if mid and 0 <= ago < 14:
                out.setdefault(mid, [0, 0])[ago // 7] += int(b.get("minutes") or 0)
        return out

    def add(self, rows: list[dict[str, Any]], history: dict[str, dict[str, float]],
            missions: list[dict[str, Any]]) -> None:
        """Put ``momentum`` on each open mission row; ``turned`` is True on the day its arrow changes between
        up and down (a level week in between doesn't count, and the first arrow isn't a change)."""
        today = self.clock.now().date()
        inputs, minutes = self._inputs(), self._minutes(missions, today)
        try:
            seen = json.loads(self.db.get_setting(KEY, "") or "{}")
        except ValueError:
            seen = {}
        before = json.dumps(seen, sort_keys=True)
        for row in rows:
            mid = str(row["id"])
            m = None
            if row.get("status") != "done":
                m = score(row, history.get(mid) or {}, inputs.get(mid) or [],
                          tuple(minutes.get(mid) or (0, 0)), today)
            row["momentum"] = m
            if m is None:
                continue
            old = seen.get(mid) or {}
            if m["dir"] != "flat" and m["dir"] != old.get("dir"):
                old = seen[mid] = {"dir": m["dir"], "turned": today.isoformat() if old else ""}
            m["turned"] = m["dir"] != "flat" and old.get("turned") == today.isoformat()
        if json.dumps(seen, sort_keys=True) != before:
            self.db.set_setting(KEY, json.dumps(seen))
