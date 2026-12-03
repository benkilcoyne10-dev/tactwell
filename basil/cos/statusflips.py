"""Status flip alerts: when a mission's computed status flips (on track -> behind -> at risk, or back), one heads-up
line with the cause in numbers, once per flip ("Campaign went behind: 41 of 150 signatures, 12 days left; at this
pace 96 by Dec 10, about 9 more a day").

Basil remembers each mission's last rated status. A change between on track, behind and at risk is a flip; "no
data yet" and "done" are never flips (and a mission seen for the first time only sets the baseline), so a broken
source can't raise a false alarm. A flip shows for the rest of that day and is keyed by mission, direction and day,
so it never repeats, and it can be muted like any heads-up kind ("stop telling me about mission status").
"""

from __future__ import annotations

import json
import logging
from datetime import datetime
from typing import Any

log = logging.getLogger(__name__)

LAST_KEY = "missions.last_status"
FLIPS_KEY = "missions.flips"
RATED = ("on_track", "behind", "at_risk")
LABEL = {"on_track": "on track", "behind": "behind", "at_risk": "at risk"}
WORSE = {"on_track": 0, "behind": 1, "at_risk": 2}
KEEP = 30  # flips remembered (for the record and for "no repeats")


def cause(row: dict[str, Any]) -> str:
    """The numbers behind a status: "41 of 150 signatures, 12 days left", plus the pace line when there is one."""
    value, target, unit = row.get("value"), row.get("target"), str(row.get("unit") or "").strip()
    bits: list[str] = []
    if value is not None and target:
        bits.append(f"{float(value):g} of {float(target):g}{' ' + unit if unit else ''}")
    elif value is not None:
        bits.append(f"{float(value):g}{' ' + unit if unit else ''}")
    left = row.get("days_left")
    if left is not None and left >= 0 and bits:
        bits[-1] += f", {left} day{'' if left == 1 else 's'} left"
    pace = (row.get("pace") or {}).get("line") if isinstance(row.get("pace"), dict) else ""
    if pace:
        bits.append(str(pace))
    return "; ".join(bits)


def detect(last: dict[str, str], rows: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """Compare the board with the last statuses seen: (flips, the new last-status map). Pure."""
    flips: list[dict[str, Any]] = []
    seen = dict(last)
    for r in rows:
        mid, now = str(r.get("id") or ""), r.get("status")
        if not mid or now not in RATED or r.get("proposed"):
            continue  # unrated, done or only proposed: never a flip, and the baseline is kept as it was
        before = seen.get(mid)
        seen[mid] = str(now)
        if before in RATED and before != now:
            flips.append({"id": mid, "name": str(r.get("name") or mid), "from": before, "to": now,
                          "worse": WORSE[str(now)] > WORSE[str(before)], "cause": cause(r)})
    return flips, seen


def line(flip: dict[str, Any]) -> str:
    went = f"went {LABEL[flip['to']]}" if flip["worse"] else f"is back to {LABEL[flip['to']]}"
    return f"{flip['name']} {went}" + (f": {flip['cause']}" if flip.get("cause") else "")


class StatusFlips:
    def __init__(self, db: Any, missions: Any) -> None:
        self.db = db
        self.missions = missions

    def _get(self, key: str, default: Any) -> Any:
        try:
            return json.loads(self.db.get_setting(key, "") or "null") or default
        except (ValueError, TypeError):
            return default

    def check(self, now: datetime) -> list[dict[str, Any]]:
        """Look at the board once: record any flips (stamped with today's date) and the new baseline."""
        rows = self.missions.board().get("missions", [])
        flips, seen = detect(self._get(LAST_KEY, {}), rows)
        if seen != self._get(LAST_KEY, {}):
            self.db.set_setting(LAST_KEY, json.dumps(seen))
        if flips:
            day = now.date().isoformat()
            log_ = self._get(FLIPS_KEY, [])
            for f in flips:
                f["day"] = day
                log.info("mission status flip: %s %s -> %s", f["id"], f["from"], f["to"])
            self.db.set_setting(FLIPS_KEY, json.dumps((log_ + flips)[-KEEP:]))
        return flips

    def heads_up(self, now: datetime) -> list[dict[str, Any]]:
        try:
            self.check(now)
        except Exception:  # noqa: BLE001 - a broken board never breaks the heads-up row
            log.debug("status flips: check failed", exc_info=True)
        day = now.date().isoformat()
        today = [f for f in self._get(FLIPS_KEY, []) if f.get("day") == day]
        latest: dict[str, dict[str, Any]] = {}
        for f in today:
            latest[f["id"]] = f  # a mission that flipped twice today shows only where it ended up
        out = []
        for f in latest.values():
            text = line(f)
            out.append({"key": f"missionflip:{f['id']}:{f['to']}:{day}", "kind": "mission", "icon": "target",
                        "tone": "warn" if f["worse"] else "glow", "text": text,
                        "short": f"{f['name']}: {LABEL[f['to']]}", "urgent": False, "rank": 4 if f["worse"] else 7,
                        "say": f"Heads up: {text}."})
        return out
