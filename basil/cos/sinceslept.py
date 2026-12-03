"""Since you slept (BACKLOG §23, vision 2026-11-28): what moved while the user slept, deltas only.

At 10 PM (or the first time anything asks after 10 PM) every mission's reading is kept as the night's baseline.
From 5 AM to noon the next morning, Today and Mission Control show one band with what changed since then: a
metric that moved ("Signatures +3: 41 → 44"), a status that flipped, and work the night shift finished. Real
readings only: a mission with no data source has nothing to compare, and when nothing moved there is no band.

When no 10 PM baseline was kept (Basil was off), the mission history's last reading from before today is used
instead, so the band reads "since yesterday" rather than "overnight". No model call, no network.
"""
from __future__ import annotations

import json
import logging
import re
from datetime import date, datetime, time, timedelta
from typing import Any

log = logging.getLogger(__name__)

KEY = "sinceslept.snap"  # {"day": "YYYY-MM-DD", "at": iso, "missions": {id: {name, unit, value, status}}}
SEEN_KEY = "sinceslept.seen"  # the morning ("YYYY-MM-DD") the user dismissed the band
SNAP_AT = time(22, 0)
SHOW_FROM, SHOW_UNTIL = time(5, 0), time(12, 0)
HIST_KEY = "missions.history"  # the missions engine's daily readings (missions.HIST_KEY)
STATUS_WORDS = {"on_track": "on track", "behind": "behind", "at_risk": "at risk", "done": "done", "unknown": "unrated"}
_WHEN = r"(?:overnight|last night|while i (?:was asleep|slept)|since (?:last night|yesterday|i went to bed))"
ASK = re.compile(r"^(?:basil[, ]+)?(?:what moved(?: " + _WHEN + r")?|what (?:changed|happened) " + _WHEN +
                 r"|since i slept|since you slept|what did i miss overnight|overnight report|"
                 r"did anything move " + _WHEN + r")\??$")


def _fmt(v: float) -> str:
    return f"{v:g}"


class SinceYouSlept:
    def __init__(self, db: Any, clock: Any, missions: Any, nightshift: Any = None) -> None:
        self.db, self.clock, self.missions, self.nightshift = db, clock, missions, nightshift

    # ------------------------------------------------------------------ the 10 PM baseline
    def _rows(self) -> list[dict[str, Any]]:
        try:
            return list(self.missions.board().get("missions", []))
        except Exception:  # noqa: BLE001 - no board, no band (never a guess)
            log.debug("sinceslept: board failed", exc_info=True)
            return []

    def _load(self) -> dict[str, Any]:
        try:
            data = json.loads(self.db.get_setting(KEY, "") or "{}")
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}

    def snapshot(self, force: bool = False) -> dict[str, Any] | None:
        """Keep tonight's baseline once, at or after 10 PM. Returns it when one was written."""
        now = self.clock.now()
        if not force and now.time() < SNAP_AT:
            return None
        day = now.date().isoformat()
        if not force and self._load().get("day") == day:
            return None
        rows = {}
        for r in self._rows():
            if r.get("value") is None:
                continue  # no real reading tonight, nothing to compare in the morning
            rows[str(r["id"])] = {"name": r.get("name", ""), "unit": r.get("unit", ""),
                                  "value": float(r["value"]), "status": r.get("status", "unknown")}
        snap = {"day": day, "at": now.isoformat(timespec="minutes"), "missions": rows}
        self.db.set_setting(KEY, json.dumps(snap))
        return snap

    def tick(self) -> None:
        """Cheap: called whenever Today or Missions is read, so the baseline is taken without a scheduler."""
        try:
            self.snapshot()
        except Exception:  # noqa: BLE001
            log.debug("sinceslept: snapshot failed", exc_info=True)

    # ------------------------------------------------------------------ the morning
    def _baseline(self, today: date) -> tuple[str, dict[str, dict[str, Any]], datetime | None]:
        """("overnight", rows, at) from last night's snapshot, else ("since yesterday", rows, None) from history."""
        snap = self._load()
        if snap.get("day") == (today - timedelta(days=1)).isoformat() and isinstance(snap.get("missions"), dict):
            try:
                at = datetime.fromisoformat(str(snap.get("at")))
            except ValueError:
                at = None
            return "overnight", snap["missions"], at
        try:
            hist = json.loads(self.db.get_setting(HIST_KEY, "") or "{}")
        except ValueError:
            hist = {}
        rows: dict[str, dict[str, Any]] = {}
        for mid, days in (hist.items() if isinstance(hist, dict) else []):
            if not isinstance(days, dict):
                continue
            before = sorted(k for k in days if k < today.isoformat())
            if before:
                try:
                    rows[mid] = {"value": float(days[before[-1]]), "status": None}
                except (TypeError, ValueError):
                    continue
        return "since yesterday", rows, None

    def _night_jobs(self, since: datetime | None, today: date) -> list[dict[str, Any]]:
        if self.nightshift is None:
            return []
        out = []
        try:
            jobs = self.nightshift.jobs()
        except Exception:  # noqa: BLE001
            return []
        for j in jobs:
            if j.get("status") != "done" or not j.get("done_at"):
                continue
            try:
                done = datetime.fromisoformat(str(j["done_at"]))
            except ValueError:
                continue
            after = done.replace(tzinfo=None) >= since.replace(tzinfo=None) if since else done.date() >= today - timedelta(days=1)
            if after:
                out.append({"task": str(j.get("task", ""))[:80], "path": j.get("path", "")})
        return out

    def report(self) -> dict[str, Any]:
        """Everything that moved since the baseline, whatever the hour (the voice answer uses it all day)."""
        self.tick()
        now = self.clock.now()
        today = now.date()
        basis, base, at = self._baseline(today)
        items = []
        for r in self._rows():
            mid = str(r.get("id"))
            then = base.get(mid)
            if then is None or r.get("value") is None:
                continue
            was, is_ = float(then["value"]), float(r["value"])
            delta = round(is_ - was, 2)
            s_from, s_to = then.get("status"), r.get("status")
            flipped = bool(s_from) and s_from != s_to and s_to != "unknown" and s_from != "unknown"
            if not delta and not flipped:
                continue
            bits = []
            if delta:
                bits.append(f"{r.get('unit') or 'points'} {'+' if delta > 0 else '−'}{_fmt(abs(delta))}: "
                            f"{_fmt(was)} → {_fmt(is_)}")
            if flipped:
                bits.append(f"now {STATUS_WORDS.get(s_to, s_to)} (was {STATUS_WORDS.get(s_from, s_from)})")
            items.append({"mission": mid, "name": r.get("name", ""), "from": was, "to": is_, "delta": delta,
                          "unit": r.get("unit", ""), "status_from": s_from, "status_to": s_to, "flipped": flipped,
                          "line": f"{r.get('name', '')}: {', '.join(bits)}"})
        jobs = self._night_jobs(at, today)
        lines = [i["line"] for i in items]
        if jobs:
            first = jobs[0]["task"]
            more = f" and {len(jobs) - 1} more" if len(jobs) > 1 else ""
            lines.append(f"Night shift finished \"{first}\"{more}")
        say = (("Since you slept: " if basis == "overnight" else "Since yesterday: ") + "; ".join(lines) + ".") if lines else ""
        return {"basis": basis, "since": at.isoformat(timespec="minutes") if at else None, "items": items,
                "night_shift": jobs, "lines": lines, "say": say, "moved": bool(lines)}

    def band(self) -> dict[str, Any]:
        """The morning band for Today and Mission Control: shown 5 AM–noon, only when something moved, until seen."""
        now = self.clock.now()
        rep = self.report()
        in_window = SHOW_FROM <= now.time() < SHOW_UNTIL
        seen = self.db.get_setting(SEEN_KEY, "") == now.date().isoformat()
        rep["show"] = bool(rep["moved"] and in_window and not seen)
        return rep

    def mark_seen(self) -> None:
        self.db.set_setting(SEEN_KEY, self.clock.now().date().isoformat())

    def answer(self, text: str) -> str | None:
        t = re.sub(r"\s+", " ", str(text or "").strip().lower().rstrip(".!"))
        if not ASK.match(t):
            return None
        rep = self.report()
        if rep["say"]:
            return rep["say"]
        return ("Nothing moved overnight: every mission reads the same as at 10 PM." if rep["basis"] == "overnight"
                else "Nothing has moved since yesterday's readings.")
