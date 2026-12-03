"""How long since…: "How long since I trained?", "since my last sauna", "since I heard from Dana", "since I
finished a plan step", "since I meditated".

Answered instantly from the user's own records with no model call, always with the date: workouts (real Garmin or
logged, never the simulator's samples), lifts, habit check-ins, pain-journal tags (sauna, cold plunge), real
Gmail and the Fresh Start plan. When there's nothing on record, he says so instead of guessing.
"""
from __future__ import annotations

import json
import re
from datetime import date, datetime
from typing import Any

from .mailwatch import mentions

_ASK = re.compile(r"^(?:how long(?: has it been| is it| has it)? since|when did i last|when was the last time i|"
                  r"when'?s the last time i|how many days since)\s+(?P<what>.+)$")
# the whole question has to be about training: "run the dishwasher" goes to the model
_TRAIN = re.compile(r"(?:(?:i|i've|ive|my|the|a|last) )*(?:(?:been|go|gone|went) "
                    r"(?:to the gym|for an? (?:run|lift|workout))|"
                    r"(?:was )?(?:at|to) the gym|hit the gym|(?:do |did |had |got |done )?(?:a |some )?"
                    r"(?:train(?:ed|ing)?|work(?:ed)? ?out|lift(?:ed|ing)?(?: weights)?|gym(?: session| visit| day)?|"
                    r"exercised?|ran|run|cardio)(?: session)?)")
_MAIL = re.compile(r"\b(?:heard from|email(?:ed)? from|got (?:an )?email from|mail from|word from)\s+(?P<who>[\w .'-]{2,40})$")
_PLAN = re.compile(r"\b(finished|did|completed|checked off|knocked out)\b.*\b(plan )?step\b|\bplan step\b")
_TAG = re.compile(r"\b(sauna|cold plunge|plunge|ice bath)\b")
FAKE = ("demo", "simulator", "sim")


def _ago(day: date, today: date) -> str:
    n = (today - day).days
    return "today" if n == 0 else "1 day" if n == 1 else f"{n} days"


def _day(day: date) -> str:
    return f"{day:%a %b} {day.day}"


class Since:
    def __init__(self, db: Any, clock: Any, fresh: Any = None, habits: Any = None) -> None:
        self.db = db
        self.clock = clock
        self.fresh = fresh
        self.habits = habits

    def answer(self, text: str) -> str | None:
        t = re.sub(r"\s+", " ", re.sub(r"^\s*(hey |ok |okay )?basil[, ]+", "", text.strip().lower())).rstrip("?.! ")
        m = _ASK.match(t)
        if not m:
            return None
        what = re.sub(r"^(my |the |i |a )+", "", m.group("what")).replace("my last ", "").replace("the last ", "")
        today = self.clock.now().date()
        mail = _MAIL.search(m.group("what"))
        if mail:
            return self._mail(mail.group("who").strip(), today)
        if _PLAN.search(m.group("what")):
            return self._plan(today)
        tag = _TAG.search(what)
        if tag:
            return self._tag(tag.group(1), today)
        habit = self._habit(what, today)
        if habit:
            return habit
        if _TRAIN.fullmatch(m.group("what")):
            return self._training(today)
        return None

    # ------------------------------------------------------------------ sources
    def _training(self, today: date) -> str:
        marks = ",".join("?" * len(FAKE))
        row = self.db.one(f"SELECT date, start, kind FROM workouts WHERE COALESCE(source, '') NOT IN ({marks}) "
                          "ORDER BY date DESC, start DESC LIMIT 1", FAKE)
        lift = self.db.one("SELECT day, exercise FROM lift_sets ORDER BY day DESC, id DESC LIMIT 1") if self._has("lift_sets") else None
        best: tuple[date, str] | None = None
        if row:
            best = (date.fromisoformat(row["date"]), str(row["kind"] or "a workout"))
        if lift and (best is None or date.fromisoformat(lift["day"]) > best[0]):
            best = (date.fromisoformat(lift["day"]), f"{lift['exercise']} in the gym log")
        if best is None:
            return "I don't have a workout on record yet."
        day, what = best
        return f"{_ago(day, today).capitalize()}: {what.lower() if what[:1].isupper() and ' ' in what else what} on {_day(day)}."

    def _mail(self, who: str, today: date) -> str:
        who = re.sub(r"^(my |the )", "", who)
        rows = self.db.query("SELECT sender, subject, received, created_at FROM inbox_items WHERE source IN ('google', "
                             "'gmail') AND LOWER(sender) LIKE ? ORDER BY created_at DESC", (f"%{who.lower()}%",)) \
            if self._has("inbox_items") else []
        row = next((r for r in rows if mentions(who, str(r["sender"] or ""))), None)
        if not row:
            return f"I don't see an email from {who.title() if who.islower() else who} in what I've read."
        when = _received(row, today, self.clock.now().tzinfo)
        name = re.sub(r"\s*<[^>]+>", "", str(row["sender"] or who)).strip('" ') or who
        subject = f' ("{row["subject"]}")' if row.get("subject") else ""
        return f"{_ago(when, today).capitalize()}: {name} on {_day(when)}{subject}."

    def _plan(self, today: date) -> str:
        if self.fresh is None or not getattr(self.fresh, "available", False):
            return "There's no plan loaded to check."
        done = [(float(v.get("at") or 0), k) for k, v in self.fresh._status().items() if v.get("status") == "done"]
        if not done:
            return "No plan step is marked done yet."
        at, key = max(done)
        day = datetime.fromtimestamp(at).date()
        title = next((i["title"] for i in self.fresh.items() if i["key"] == key), "a step")
        return f"{_ago(day, today).capitalize()}: {title} on {_day(day)}."

    def _tag(self, tag: str, today: date) -> str:
        want = "cold plunge" if tag in ("plunge", "ice bath") else tag
        row = self.db.one("SELECT day FROM pain_tags WHERE LOWER(tag) LIKE ? ORDER BY day DESC LIMIT 1",
                          (f"%{want.split()[0]}%",)) if self._has("pain_tags") else None
        if not row:
            return f"I don't have a {want} on record yet. Tell me when you do one and I'll keep track."
        day = date.fromisoformat(row["day"])
        return f"{_ago(day, today).capitalize()}: your last {want} was {_day(day)}."

    def _habit(self, what: str, today: date) -> str | None:
        if not self._has("habits"):
            return None
        for h in self.db.query("SELECT key, name FROM habits WHERE COALESCE(archived, 0) = 0"):
            name = str(h["name"] or "").lower()
            stem = name.split()[0] if name else ""
            if stem and len(stem) > 3 and (stem[:5] in what or what.split()[0][:5] == stem[:5]):
                row = self.db.one("SELECT day FROM habit_log WHERE key=? ORDER BY day DESC LIMIT 1", (h["key"],))
                if not row:
                    return f"No check-off on file for {h['name']} yet."
                day = date.fromisoformat(row["day"])
                return f"{_ago(day, today).capitalize()}: you checked off {h['name']} on {_day(day)}."
        return None

    def _has(self, table: str) -> bool:
        return bool(self.db.one("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)))


def _received(row: dict[str, Any], today: date, tz: Any) -> date:
    from email.utils import parsedate_to_datetime

    raw = str(row.get("received") or "")
    try:
        got = parsedate_to_datetime(raw) if raw and not raw[:4].isdigit() else datetime.fromisoformat(raw)
        return (got.astimezone(tz) if got.tzinfo else got).date()  # The user's day, not the header's zone
    except (TypeError, ValueError, IndexError):
        return datetime.fromtimestamp(float(row.get("created_at") or 0)).date() if row.get("created_at") else today
