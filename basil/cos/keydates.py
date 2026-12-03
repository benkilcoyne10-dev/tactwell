"""Key dates: the deadlines that matter, counted down where the user will see them.

A small editable list in data/key_dates.yaml (personal, git-ignored): each entry has a date, optional time,
a title, how many days ahead it starts showing (`warn_days`) and where the date came from. Basil adds
dates when the user mentions a deadline (`key_date_add`), and heads-up turns them into countdown chips; the
last day before a timed deadline is said out loud once.

The first entries are the Franklin 2027 spring election dates for school board candidates, from the
Franklin Elections Commission timeline, because nomination papers start circulating on the user's move-in day.
"""
from __future__ import annotations

from ..localpack import L

import json
import logging
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import yaml

log = logging.getLogger(__name__)

STEC = L("https://elections.example/timeline")  # STEC 2027 spring election timeline (reported)
SEED = [
    {"date": "2026-12-01", "title": "School board nomination papers can start circulating", "warn_days": 7,
     "tag": "school board", "source": STEC},
    {"date": "2027-01-05", "time": "17:00", "title": "School board nomination papers due", "warn_days": 21,
     "tag": "school board", "source": STEC},
    {"date": "2027-01-08", "time": "17:00", "title": "Last day to challenge nomination papers", "warn_days": 3,
     "tag": "school board", "source": STEC},
    {"date": "2027-02-16", "title": "Spring primary", "warn_days": 7, "tag": "school board",
     "source": L("https://elections.example/school-board")},
    {"date": "2027-04-06", "title": "Spring election", "warn_days": 14, "tag": "school board",
     "source": L("https://elections.example/school-board")},
]


class KeyDates:
    def __init__(self, path: Path, clock: Any, seed: list[dict[str, Any]] | None = None) -> None:
        self.seed = SEED if seed is None else seed  # sample dates for a demo store; [] = start empty
        self.path = Path(path)
        self.clock = clock
        self._said_broken = False
        self._parsed: tuple[str, list[Any]] | None = None  # the last good text and what it parsed to

    def _read(self) -> list[Any] | None:
        """The file's entries as written, or None when it doesn't read as a list (logged once per breakage)."""
        try:
            text = self.path.read_text(encoding="utf-8")
            if self._parsed and self._parsed[0] == text:  # parsing the YAML held the loop; reading it doesn't
                return list(self._parsed[1])
            raw = yaml.safe_load(text) or []
            if not isinstance(raw, list):
                raise ValueError("not a list of dates")
        except (OSError, ValueError, yaml.YAMLError):  # ValueError: an impossible date such as 2027-13-01
            if not self._said_broken:
                log.exception("could not read %s; Basil won't change it until it's fixed", self.path)
            self._said_broken = True
            return None
        self._said_broken = False
        self._parsed = (text, raw)
        return list(raw)

    @staticmethod
    def _entry(item: Any) -> dict[str, Any] | None:
        try:
            day = item["date"] if isinstance(item["date"], date) else date.fromisoformat(str(item["date"]))
            out = {**item, "date": day.isoformat(), "title": str(item.get("title") or "Deadline"),
                   "warn_days": int(item.get("warn_days") or 7)}
            at = item.get("time")
            if isinstance(at, int) and 0 <= at < 1440:  # YAML reads an unquoted 17:00 as 1020
                out["time"] = f"{at // 60:02d}:{at % 60:02d}"
            elif at and not re.fullmatch(r"(?:[01]?\d|2[0-3]):[0-5]\d", str(at)):
                out.pop("time", None)  # unreadable: the date still counts
            return out
        except (KeyError, ValueError, TypeError, AttributeError):
            return None

    def all(self) -> list[dict[str, Any]]:
        if not self.path.is_file():
            self._write(self.seed)
        out = [e for e in map(self._entry, self._read() or []) if e]
        return sorted(out, key=lambda i: (i["date"], str(i.get("time") or "")))

    def _write(self, items: list[dict[str, Any]]) -> None:
        kept: list[Any] = []
        if self.path.is_file():
            raw = self._read()
            if raw is None:
                raise ValueError(f"{self.path.name} doesn't read as a list of dates, so nothing was changed")
            kept = [i for i in raw if self._entry(i) is None]  # a mistyped entry stays in the file for the user to fix
        self.path.parent.mkdir(parents=True, exist_ok=True)
        header = ("# Key dates Basil counts down. Edit freely: date (YYYY-MM-DD), optional time (HH:MM), title,\n"
                  "# warn_days (how many days ahead it shows), tag, source.\n")
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(header + yaml.safe_dump(items + kept, sort_keys=False, allow_unicode=True), encoding="utf-8")
        tmp.replace(self.path)

    def upcoming(self, days: int = 60, routine: bool = False) -> list[dict[str, Any]]:
        """Dates in the next ``days``. A ``routine`` one (a practice, a game) is no deadline: only on request."""
        today = self.clock.now().date()
        out = []
        for item in self.all():
            left = (date.fromisoformat(item["date"]) - today).days
            if 0 <= left <= days and (routine or not item.get("routine")):
                out.append({**item, "days_left": left})
        return out

    def add(self, day: str, title: str, time_: str = "", warn_days: int = 7, tag: str = "", source: str = "",
            routine: bool = False) -> dict[str, Any]:
        date.fromisoformat(day)  # validates
        if time_:
            datetime.strptime(time_, "%H:%M")
        title = " ".join(title.split())[:120]
        if not title:
            raise ValueError("what's the deadline?")
        items = [{k: v for k, v in i.items() if k != "days_left"} for i in self.all()]
        item = {"date": day, "title": title, "warn_days": max(1, min(int(warn_days), 90))}
        if time_:
            item["time"] = time_
        if tag:
            item["tag"] = tag
        if source:
            item["source"] = source
        if routine:
            item["routine"] = True
        items = [i for i in items if not (i["date"] == day and i["title"].lower() == title.lower())] + [item]
        self._write(sorted(items, key=lambda i: i["date"]))
        return item

    def cancel_routine(self, day: str, tag: str, prefix: str) -> list[str]:
        """Drop that day's routine dates with this tag whose title starts with ``prefix``; their titles."""
        items = self.all()
        gone = [i for i in items if i.get("routine") and i.get("tag") == tag and i["date"] == day
                and i["title"].startswith(prefix)]
        if gone:
            self._write([i for i in items if i not in gone])
        return [i["title"] for i in gone]

    def replace_auto(self, origin: str, items: list[dict[str, Any]]) -> int:
        """Swap in the dates another module works out (marked ``auto: origin``), leaving the user's own entries alone.
        Returns how many auto entries there are now."""
        current = self.all()
        keep = [i for i in current if i.get("auto") != origin]
        fresh = [{**i, "auto": origin} for i in items]
        def norm(rows: list[dict[str, Any]]) -> list[str]:
            return sorted(json.dumps(r, sort_keys=True, default=str) for r in rows)

        if norm([i for i in current if i.get("auto") == origin]) != norm(fresh):
            self._write(sorted(keep + fresh, key=lambda i: (i["date"], str(i.get("time") or ""))))
        return len(fresh)

    def matching(self, title: str) -> list[dict[str, Any]]:
        """The dates a name means: that exact title, else every title with those whole words. "" means none."""
        want = " ".join(str(title).split()).lower()
        if not want:
            return []
        items = self.all()
        exact = [i for i in items if i["title"].lower() == want]
        return exact or [i for i in items if re.search(rf"(?<!\w){re.escape(want)}(?!\w)", i["title"].lower())]

    @staticmethod
    def several(hits: list[dict[str, Any]]) -> bool:
        """A name that doesn't say which: different titles, or one routine title on several days."""
        return (len({h["title"].lower() for h in hits}) > 1
                or (any(h.get("routine") for h in hits) and len({h["date"] for h in hits}) > 1))

    def remove(self, title: str, day: str = "") -> int:
        """Remove one date by name. A name that fits several different dates removes none ("school board" is the
        papers, the deadline, the primary and the election): the caller asks which."""
        hits = [h for h in self.matching(title) if not day or h["date"] == day]
        gone = set() if self.several(hits) else {(h["title"].lower(), h["date"]) for h in hits}
        items = self.all()
        keep = [i for i in items if (i["title"].lower(), i["date"]) not in gone]
        self._write(keep)
        return len(items) - len(keep)


def countdown_text(item: dict[str, Any]) -> str:
    left = item["days_left"]
    day = date.fromisoformat(item["date"])
    when = day.strftime("%a %b ") + str(day.day)
    if item.get("time"):
        when += " " + datetime.strptime(item["time"], "%H:%M").strftime("%I:%M %p").lstrip("0").replace(":00 ", " ")
    lead = "today" if left == 0 else "tomorrow" if left == 1 else f"in {left} days"
    return f"{item['title']} {lead} ({when})"


def register_keydate_tools(registry: Any, keydates: KeyDates) -> None:
    from ..skills.registry import Tool, obj_schema

    async def listing(a: dict[str, Any], c: Any) -> Any:
        return {"upcoming": keydates.upcoming(int(a.get("days", 120)))}

    async def adding(a: dict[str, Any], c: Any) -> Any:
        return {"saved": keydates.add(str(a["date"]), str(a["title"]), str(a.get("time") or ""),
                                      int(a.get("warn_days") or 7), str(a.get("tag") or ""), str(a.get("source") or ""))}

    async def removing(a: dict[str, Any], c: Any) -> Any:
        day = str(a.get("date") or "")
        hits = [h for h in keydates.matching(str(a["title"])) if not day or h["date"] == day]
        if keydates.several(hits):
            return {"removed": 0, "matches": [f"{h['title']} ({h['date']})" for h in hits][:8],
                    "note": "More than one date fits that name, so nothing was removed: ask the user which one, then "
                            "remove it by its full title and date."}
        return {"removed": keydates.remove(str(a["title"]), day)}

    registry.register(Tool("key_dates", "Upcoming deadlines Basil counts down (school board filing, election dates, "
                                        "anything the user added).", obj_schema({"days": {"type": "integer"}}), listing,
                           category="reminders"))
    registry.register(Tool("key_date_add", "Save a deadline so Basil counts it down: when the user mentions a due date that "
                                           "matters (forms, filings, renewals, events). Not for routine reminders.",
                           obj_schema({"date": {"type": "string", "description": "YYYY-MM-DD"},
                                       "title": {"type": "string"}, "time": {"type": "string", "description": "HH:MM"},
                                       "warn_days": {"type": "integer"}, "tag": {"type": "string"},
                                       "source": {"type": "string"}}, ["date", "title"]), adding, category="reminders"))
    registry.register(Tool("key_date_remove", "Remove a key date by (part of) its title.",
                           obj_schema({"title": {"type": "string"}}, ["title"]), removing, category="reminders"))
