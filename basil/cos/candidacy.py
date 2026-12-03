"""School board candidacy kit and signature tracker: one card for Dec 1 → Jan 5 5 PM, covering days left
to file, signatures collected against the clerk's required range plus a 25% buffer for invalid lines, the
forms checklist and the clerk's answers.

The required range comes only from what the clerk told the user (the "signatures" answer on the clerk sheet). Until
then the card says the range is unknown instead of guessing. The buffer is capped at the clerk's maximum,
because filing more than the maximum isn't allowed.
"""
from __future__ import annotations

import json
import math
import re
import time
from datetime import date, datetime, timedelta
from typing import Any

from .clerk import MOVE_IN, ClerkPrep, _due

KEY = "candidacy.sheets"
WALK_KEY = "candidacy.walk"  # per walk session: the newest revision seen, and signatures the user removed on the card
WALK_ID = re.compile(r"[a-z0-9-]{6,40}")
BUFFER = 0.25
NUM = re.compile(r"\d{1,4}")
# a calendar entry that means the user is out of town that day: a flight, a trip, travel, vacation, "away"
_AWAY = re.compile(r"\b(flights?|trip|travel(?:ing|ling)?|vacation|out of town|away)\b|\b(?:AA|UA|DL|WN|AS|B6|F9|NK)\s?\d{2,4}\b",
                   re.I)


def away_days(events: list[dict[str, Any]], first: date, last: date, tz: Any) -> dict[str, str]:
    """Days in [first, last] the calendar says the user is away (flights, trips), each with the entry that says so."""
    out: dict[str, str] = {}
    for ev in events:
        title = str(ev.get("title") or "")
        if not _AWAY.search(title):
            continue
        try:
            start = datetime.fromisoformat(str(ev["start"]).replace("Z", "+00:00"))
            end = datetime.fromisoformat(str(ev.get("end") or ev["start"]).replace("Z", "+00:00"))
        except (KeyError, ValueError):
            continue
        if ev.get("all_day") or len(str(ev["start"])) <= 10:
            d0, d1 = start.date(), end.date() - timedelta(days=1)  # all-day ends are exclusive
        else:
            if start.tzinfo is not None:
                start, end = start.astimezone(tz), end.astimezone(tz)
            d0, d1 = start.date(), end.date()
        day = max(d0, first)
        while day <= min(d1, last):
            out.setdefault(day.isoformat(), title[:80])
            day += timedelta(days=1)
    return dict(sorted(out.items()))


# weekdays the district office is taken to be closed before Jan 5 (an assumption until the clerk gives the hours)
NEW_YEAR_CLOSED = (date(2026, 12, 31), date(2027, 1, 1))


def file_by_day(due: date, closed: tuple[date, ...] = NEW_YEAR_CLOSED, snow_days: int = 1) -> date:
    """The last open weekday before the deadline day, with `snow_days` more open days held back."""
    day, left = due, snow_days + 1
    while left:
        day -= timedelta(days=1)
        if day.weekday() < 5 and day not in closed:
            left -= 1
    return day


def filing_margin(today: date, due: date, collected: int, target: int | None,
                  forms: list[dict[str, Any]]) -> dict[str, Any]:
    """The day to file with room to spare, where the pace so far (the average since Dec 1) leaves him on that day,
    and what the packet still lacks."""
    by = file_by_day(due)
    per_day = collected / ((today - MOVE_IN).days + 1) if today >= MOVE_IN and collected else None
    on_day = collected + int((per_day or 0) * max(0, (by - today).days))
    short = max(0, target - on_day) if target is not None else None
    missing = [str(f["name"]) for f in forms if f.get("status") != "filed"]
    day = f"{by:%a %b} {by.day}"
    parts = [f"File by {day} to keep a snow day in hand (weekends and New Year closures taken off Jan 5)."
             if today <= by else f"The {day} file-by day has passed: Jan 5 at 5 PM is the deadline."]
    if short is None:
        parts.append("How many you'll be short waits on the clerk's number.")
    elif per_day is None and short:
        parts.append(f"No pace yet: all {short} are still to collect.")
    elif short:
        parts.append(f"At your pace so far ({per_day:.1f} a day) you'd be {short} short of the {target} buffer then.")
    if missing:
        parts.append(f"Not filed yet: {', '.join(missing)}.")
    return {"file_by": by.isoformat(), "file_by_label": day, "short": short, "missing": missing,
            "per_day_so_far": None if per_day is None else round(per_day, 1), "line": " ".join(parts)}


# dates, years and form numbers in the clerk's answer are never a signature count
_NOT_COUNTS = re.compile(r"\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+\d{1,2}\b(?:st|nd|rd|th)?|"
                         r"\b\d{1,2}(?:st|nd|rd|th)\b|\b\d{1,2}/\d{1,2}(?:/\d{2,4})?\b|\b20\d\d\b|"
                         r"\b(?:form\s+[A-Z]*-?\d+\w*|EL-?\d+\w*)", re.I)


def parse_range(text: str | None) -> tuple[int | None, int | None]:
    """'100 to 200' → (100, 200); 'at least 100' → (100, None); nothing usable → (None, None)."""
    nums = [int(n) for n in NUM.findall(_NOT_COUNTS.sub(" ", text or "")) if 0 < int(n) < 5000]
    if not nums:
        return None, None
    if len(nums) == 1:
        return nums[0], None
    lo, hi = sorted(nums[:2])
    return lo, hi


class Candidacy:
    def __init__(self, db: Any, clock: Any, clerk: ClerkPrep) -> None:
        self.db = db
        self.clock = clock
        self.clerk = clerk

    # ------------------------------------------------------------------ sheets
    def sheets(self) -> list[dict[str, Any]]:
        try:
            data = json.loads(self.db.get_setting(KEY, "[]") or "[]")
            return [s for s in data if isinstance(s, dict)] if isinstance(data, list) else []
        except ValueError:
            return []

    def log(self, count: int, where: str = "", day: str | None = None, note: str = "",
            hour: int | None = None) -> dict[str, Any]:
        count = int(count)
        if not 1 <= count <= 500:
            raise ValueError("a sheet holds between 1 and 500 signatures")
        now = self.clock.now()
        when = day or now.date().isoformat()
        date.fromisoformat(when)  # raises ValueError on a bad date
        if hour is not None:
            hour = int(hour)
            if not 0 <= hour <= 23:
                raise ValueError("hour is 0-23")
        elif when == now.date().isoformat():
            hour = now.hour  # logged the same day: the hour he logged it is the sprint planner's best guess
        sheets = self.sheets()
        sheet = {"id": f"s{int(time.time() * 1000)}{len(sheets)}", "date": when, "count": count,
                 "where": str(where or "").strip()[:80], "note": str(note or "").strip()[:160]}
        if hour is not None:
            sheet["hour"] = hour
        sheets.append(sheet)
        self.db.set_setting(KEY, json.dumps(sheets))
        return self.kit()

    def remove(self, sheet_id: str) -> bool:
        sheets = self.sheets()
        kept = [s for s in sheets if s.get("id") != sheet_id]
        if len(kept) == len(sheets):
            return False
        self.db.set_setting(KEY, json.dumps(kept))
        walks = self._walks()
        for s in sheets:
            if s.get("id") == sheet_id and s.get("walk"):
                # removed on the card: a later sync from the phone adds only the taps made after this
                seen = walks.setdefault(s["walk"], {"rev": s.get("rev", 0)})
                seen["removed"] = int(seen.get("removed") or 0) + int(s.get("count") or 0)
                self.db.set_setting(WALK_KEY, json.dumps(walks))
        return True

    # ------------------------------------------------------------------ the doorstep walk
    def _walks(self) -> dict[str, Any]:
        try:
            data = json.loads(self.db.get_setting(WALK_KEY, "{}") or "{}")
            return data if isinstance(data, dict) else {}
        except ValueError:
            return {}

    def walk(self, entries: list[Any]) -> dict[str, Any]:
        """Take the phone's walk sessions: each carries its own id, its running total and a revision that only
        goes up. Sending one twice, or late, changes nothing, so a lost reply on a doorstep never counts twice."""
        if not isinstance(entries, list) or len(entries) > 100:
            raise ValueError("entries is a list of at most 100 walk sessions")
        today = self.clock.now().date()
        sheets, walks = self.sheets(), self._walks()
        saved: list[str] = []
        rejected: list[dict[str, str]] = []
        for e in entries:
            wid = str(e.get("id") or "") if isinstance(e, dict) else ""
            try:
                if not WALK_ID.fullmatch(wid):
                    raise ValueError("that walk has no usable id")
                count, rev = int(e["count"]), int(e["rev"])
                if not 0 <= count <= 500:
                    raise ValueError("a walk holds between 0 and 500 signatures")
                day = date.fromisoformat(str(e.get("date") or ""))
                if day > today + timedelta(days=1):
                    raise ValueError(f"{day.isoformat()} hasn't happened yet: check the phone's date")
                hour = e.get("hour")
                hour = None if hour is None else int(hour)
                if hour is not None and not 0 <= hour <= 23:
                    raise ValueError("hour is 0-23")
            except (KeyError, TypeError, ValueError) as exc:
                rejected.append({"id": wid, "error": str(exc)[:120]})
                continue
            saved.append(wid)
            seen = walks.get(wid) or {}
            if rev <= int(seen.get("rev") or 0):
                continue
            walks[wid] = {**seen, "rev": rev}
            net = count - int(seen.get("removed") or 0)
            old = next((s for s in sheets if s.get("walk") == wid), None)
            if net <= 0:
                sheets = [s for s in sheets if s.get("walk") != wid]
                continue
            sheet = {"id": f"w{wid}", "walk": wid, "rev": rev, "date": day.isoformat(), "count": net,
                     "where": str(e.get("where") or "").strip()[:80], "note": (old or {}).get("note", "")}
            if hour is not None:
                sheet["hour"] = hour
            if old is None:
                sheets.append(sheet)
            else:
                sheets[sheets.index(old)] = sheet
        self.db.set_setting(KEY, json.dumps(sheets))
        self.db.set_setting(WALK_KEY, json.dumps(walks))
        return {"saved": saved, "rejected": rejected, "kit": self.kit()}

    # ------------------------------------------------------------------ the card
    def kit(self) -> dict[str, Any]:
        now = self.clock.now()
        due = _due(now.tzinfo)
        sheets = sorted(self.sheets(), key=lambda s: (s.get("date", ""), s.get("id", "")))
        collected = sum(int(s.get("count") or 0) for s in sheets)
        answers = self.clerk.answers()
        lo, hi = parse_range((answers.get("signatures") or {}).get("text"))
        target = None
        if lo is not None:
            target = math.ceil(lo * (1 + BUFFER))
            if hi is not None:
                target = min(target, hi)
        forms = self.clerk.forms()
        window_open = now.date() >= MOVE_IN and now < due
        passed = now >= due
        days_left = 0 if passed else (due.date() - now.date()).days  # calendar days: the 4th has one day left all day
        left = ("filing deadline passed" if passed else "due today, 5 PM" if not days_left
                else f"{days_left} day{'s' if days_left != 1 else ''} to file")
        # pace to the buffer by Jan 4, so the last day is for checking and filing, not collecting
        collect_by = due.date() - timedelta(days=1)
        collect_days = max(1, (collect_by - now.date()).days + 1) if now.date() <= collect_by else 0
        per_day = math.ceil((target - collected) / collect_days) if target and collected < target and collect_days else 0
        status = self._status(collected, lo, hi, target, per_day, days_left)
        from .sigsprint import plan as sprint_plan
        sprint = sprint_plan(sheets, today=now.date(), last_day=collect_by)
        return {
            "sprint": {"line": sprint["line"], "next": sprint.get("next"), "outings": sprint["outings"]},
            "collected": collected, "sheets": sheets, "required_min": lo, "required_max": hi, "target": target,
            "buffer_pct": int(BUFFER * 100), "per_day": per_day, "days_left": days_left,
            "left": left, "passed": passed,
            "collect_from": MOVE_IN.isoformat(), "collect_by": collect_by.isoformat(), "today": now.date().isoformat(),
            "due": due.isoformat(), "window_open": window_open, "over_max": hi is not None and collected > hi,
            "under_buffer": target is not None and collected < target,
            "forms": {"filed": forms["filed"], "total": forms["total"]},
            "clerk": {"answered": sum(1 for v in answers.values() if v), "total": len(self.clerk.sheet()["questions"])},
            "status": status,
            "margin": filing_margin(now.date(), due.date(), collected, target, forms["items"]),
            "show":now < due + timedelta(days=1) and (window_open or bool(sheets))
                    and forms["filed"] < forms["total"],
        }

    async def away(self, google: Any) -> dict[str, Any]:
        """Days between Dec 1 and Jan 4 the real calendar says the user is away, for the what-if pace."""
        if google is None or getattr(google, "name", "") == "fixture":
            return {"available": False, "days": {}}
        now = self.clock.now()
        first, last = max(MOVE_IN, now.date()), _due(now.tzinfo).date() - timedelta(days=1)
        if last < first:
            return {"available": True, "days": {}}
        tz = now.tzinfo
        try:
            events = await google.events(datetime.combine(first, datetime.min.time(), tzinfo=tz),
                                         datetime.combine(last + timedelta(days=1), datetime.min.time(), tzinfo=tz))
        except Exception:  # noqa: BLE001 - no calendar: the what-if counts every day
            return {"available": False, "days": {}}
        return {"available": True, "days": away_days(events, first, last, tz)}

    @staticmethod
    def _status(collected: int, lo: int | None, hi: int | None, target: int | None, per_day: int,
                days_left: int) -> str:
        if lo is None:
            return (f"{collected} signatures so far. The required range isn't known yet: ask the clerk "
                    "(question 1 on the call sheet).")
        if hi is not None and collected > hi:
            return (f"{collected} signatures is over the clerk's maximum of {hi}. File no more than {hi}; "
                    "pick the cleanest sheets.")
        if collected >= (target or lo):
            return f"{collected} signatures: past the {target} buffer ({lo} required). Ready to check and file."
        if collected >= lo:
            return (f"{collected} signatures: the {lo} minimum is met, {target - collected} short of the "
                    f"{target} buffer for invalid lines.")
        pace = f", about {per_day} a day" if per_day and days_left else ""
        return f"{collected} of {target} (the {lo} required plus {int(BUFFER * 100)}%){pace}."


def register_candidacy_tools(registry: Any, cand: Candidacy) -> None:
    from ..skills.registry import Tool, obj_schema

    async def kit(a: dict[str, Any], c: Any) -> Any:
        out = cand.kit()
        out.pop("sheets", None)
        return {**out, "note": "Say the status in one line. The range is the clerk's; never invent one."}

    async def log_sheet(a: dict[str, Any], c: Any) -> Any:
        try:
            out = cand.log(int(a["count"]), str(a.get("where") or ""), a.get("date"), str(a.get("note") or ""),
                           a.get("hour"))
        except (ValueError, TypeError) as exc:
            return {"error": str(exc)}
        return {"logged": True, "collected": out["collected"], "status": out["status"]}

    registry.register(Tool(
        "candidacy_kit",
        "The user's school board filing status: days left to the Jan 5 5 PM deadline, signatures collected against "
        "the clerk's required range plus a 25% buffer, forms filed, clerk questions answered.",
        obj_schema({}), kit, category="cos"))
    registry.register(Tool(
        "signature_sheet",
        "Log a filled nomination-paper sheet: how many signatures it holds, where it was collected, and the date "
        "(defaults to today).",
        obj_schema({"count": {"type": "integer", "minimum": 1, "maximum": 500}, "where": {"type": "string"},
                    "date": {"type": "string", "description": "YYYY-MM-DD"}, "note": {"type": "string"},
                    "hour": {"type": "integer", "minimum": 0, "maximum": 23,
                             "description": "hour of day collected, if he says (defaults to now when logged today)"}},
                   ["count"]), log_sheet, category="cos"))
