"""Habits with GitHub-style heatmaps and soft streaks.

A streak survives one missed day per calendar week (a "freeze"), so one bad day doesn't erase a month
of work: the guilt-free streak idea from habit apps. Habits marked private never show on the ambient
wall display. Everything is local to Basil's database.
"""
from __future__ import annotations

import re
import time
from datetime import date, timedelta
from typing import Any, Callable

from ..db import Database
from ..skills.registry import Tool, ToolContext, ToolRegistry, obj_schema

SCHEMA = """
CREATE TABLE IF NOT EXISTS habits(
    key TEXT PRIMARY KEY, name TEXT NOT NULL, icon TEXT NOT NULL DEFAULT 'spark',
    private INTEGER NOT NULL DEFAULT 0, position INTEGER NOT NULL DEFAULT 0, archived INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS habit_log(
    key TEXT NOT NULL, day TEXT NOT NULL, created_at REAL NOT NULL, PRIMARY KEY(key, day));
"""
DEFAULTS = [("meditate", "Meditate 10 min", "spark"), ("train", "Train", "gym"), ("food_log", "Log food 3x", "health")]


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:40] or "habit"


class Habits:
    def __init__(self, db: Database, bus: Any = None, today_fn: Callable[[], date] = date.today,
                 time_fn: Callable[[], float] = time.time,
                 defaults: list[tuple[str, str, str]] = DEFAULTS) -> None:
        self.db, self.bus, self._today, self._time = db, bus, today_fn, time_fn
        db.conn.executescript(SCHEMA)
        if not self.db.one("SELECT 1 AS x FROM habits"):
            for pos, (key, name, icon) in enumerate(defaults):
                self.db.execute("INSERT INTO habits(key, name, icon, position, created_at) VALUES(?,?,?,?,?)",
                                (key, name, icon, pos, self._time()))

    async def _emit(self) -> None:
        if self.bus is not None:
            await self.bus.publish("habits.changed", {})

    def list(self, include_private: bool = True) -> list[dict[str, Any]]:
        rows = self.db.query("SELECT * FROM habits WHERE archived=0 ORDER BY position, created_at")
        return [r for r in rows if include_private or not r["private"]]

    async def add(self, name: str, icon: str = "spark", private: bool = False) -> dict[str, Any]:
        name = name.strip()
        if len(name) < 2:
            raise ValueError("a habit needs a name")
        key = _slug(name)
        if self.db.one("SELECT 1 AS x FROM habits WHERE key=?", (key,)):
            self.db.execute("UPDATE habits SET archived=0, name=?, private=? WHERE key=?", (name, int(private), key))
        else:
            pos = self.db.one("SELECT COALESCE(MAX(position), -1) + 1 AS p FROM habits")["p"]  # type: ignore[index]
            self.db.execute("INSERT INTO habits(key, name, icon, private, position, created_at) VALUES(?,?,?,?,?,?)",
                            (key, name, icon, int(private), pos, self._time()))
        await self._emit()
        return self.db.one("SELECT * FROM habits WHERE key=?", (key,))  # type: ignore[return-value]

    async def archive(self, key: str) -> bool:
        ok = self.db.execute("UPDATE habits SET archived=1 WHERE key=?", (key,)).rowcount > 0
        await self._emit()
        return ok

    def find(self, ref: str) -> dict[str, Any] | None:
        ref = ref.strip().lower()
        habits = self.list()
        for h in habits:
            if h["key"] == ref or h["name"].lower() == ref:
                return h
        words = [w for w in re.split(r"\W+", ref) if len(w) > 2]

        def same(a: str, b: str) -> bool:  # "meditated" ~ "meditate", "trained" ~ "train"
            return a.startswith(b) or b.startswith(a) or (len(a) >= 5 and len(b) >= 5 and a[:5] == b[:5])

        def score(h: dict[str, Any]) -> int:
            tokens = [t for t in re.split(r"\W+|_", f"{h['name']} {h['key']}".lower()) if len(t) > 2]
            return sum(any(same(w, t) for t in tokens) for w in words)

        best = max(habits, key=score, default=None)
        return best if best is not None and score(best) > 0 else None

    async def set(self, key: str, day: str | None = None, done: bool = True) -> dict[str, Any]:
        habit = self.find(key)
        if habit is None:
            raise KeyError(f"no habit {key!r}")
        d = date.fromisoformat(day) if day else self._today()
        if d > self._today():
            raise ValueError("can't log a habit in the future")
        if done:
            self.db.execute("INSERT OR IGNORE INTO habit_log(key, day, created_at) VALUES(?,?,?)",
                            (habit["key"], d.isoformat(), self._time()))
        else:
            self.db.execute("DELETE FROM habit_log WHERE key=? AND day=?", (habit["key"], d.isoformat()))
        await self._emit()
        return self.stats(habit["key"])

    def days(self, key: str) -> set[str]:
        logged = {r["day"] for r in self.db.query("SELECT day FROM habit_log WHERE key=?", (key,))}
        if key == "train":
            # A workout your watch recorded counts as training, no check-off needed (demo rows never count).
            try:
                logged |= {r["date"] for r in self.db.query("SELECT DISTINCT date FROM workouts WHERE source != 'demo'")}
            except Exception:  # noqa: BLE001  (no workouts table in a bare database)
                pass
        return logged

    @staticmethod
    def streak(done: set[str], today: date) -> int:
        """Consecutive days done, ending today (or yesterday if today isn't done yet), forgiving one
        missed day per Monday-to-Sunday week."""
        yesterday = today - timedelta(days=1)
        if today.isoformat() not in done and yesterday.isoformat() not in done:
            # Yesterday can still be the free miss: show what logging today would give, less today itself.
            return Habits.streak(done | {today.isoformat()}, today) - 1
        d = today if today.isoformat() in done else today - timedelta(days=1)
        count, frozen_weeks = 0, set()
        while True:
            if d.isoformat() in done:
                count += 1
            else:
                week = d.isocalendar()[:2]
                if week in frozen_weeks or count == 0:
                    break
                frozen_weeks.add(week)  # one free miss this week
            d -= timedelta(days=1)
            if count > 3660:
                break
        return count

    def stats(self, key: str, weeks: int = 16) -> dict[str, Any]:
        habit = self.db.one("SELECT * FROM habits WHERE key=?", (key,))
        if habit is None:
            raise KeyError(key)
        today = self._today()
        done = self.days(key)
        start = today - timedelta(days=today.weekday()) - timedelta(weeks=weeks - 1)  # Monday, `weeks` ago
        grid = [(start + timedelta(days=i)).isoformat() for i in range((today - start).days + 1)]
        last30 = sum(1 for i in range(30) if (today - timedelta(days=i)).isoformat() in done)
        out = {**habit, "done_today": today.isoformat() in done, "streak": self.streak(done, today),
               "last30": last30, "grid_start": start.isoformat(), "days": [d for d in grid if d in done]}
        if habit["private"]:  # private habits never reach the wall display (snapshot(include_private=False))
            out["weekly"] = self.weekly(done, today)
        return out

    @staticmethod
    def weekly(done: set[str], today: date, weeks: int = 8) -> list[dict[str, Any]]:
        """Days done in each finished Monday-to-Sunday week, oldest first, starting with the first week logged."""
        if not done:
            return []
        this_week = today - timedelta(days=today.weekday())
        first = date.fromisoformat(min(done))
        mondays = (this_week - timedelta(weeks=n) for n in range(weeks, 0, -1))
        return [{"week": m.isoformat(), "days": sum((m + timedelta(days=i)).isoformat() in done for i in range(7))}
                for m in mondays if m + timedelta(days=6) >= first]

    def snapshot(self, include_private: bool = True, weeks: int = 16) -> dict[str, Any]:
        return {"today": self._today().isoformat(),
                "habits": [self.stats(h["key"], weeks) for h in self.list(include_private)]}


def register_habit_tools(registry: ToolRegistry, habits: Habits) -> None:
    async def habit_log(a: dict[str, Any], c: ToolContext) -> Any:
        return await habits.set(a["habit"], a.get("day") or None, bool(a.get("done", True)))

    async def habit_list(a: dict[str, Any], c: ToolContext) -> Any:
        return habits.snapshot(weeks=4)

    async def habit_add(a: dict[str, Any], c: ToolContext) -> Any:
        return await habits.add(a["name"], private=bool(a.get("private")))

    registry.register(Tool("habit_log", "Check off (or undo) one of the user's habits for today or a past day, when he "
                           "says he did it (e.g. 'I meditated', 'trained this morning').",
                           obj_schema({"habit": {"type": "string"}, "day": {"type": "string", "description": "YYYY-MM-DD"},
                                       "done": {"type": "boolean"}}, ["habit"]), habit_log, category="health"))
    registry.register(Tool("habit_list", "the user's habits with current streaks and the last 30 days; private habits also "
                           "carry days done per finished week (the trend).", obj_schema(),
                           habit_list, category="health"))
    registry.register(Tool("habit_add", "Start tracking a new habit the user asks for. private=true keeps it off the wall "
                           "display.", obj_schema({"name": {"type": "string", "minLength": 2},
                                                   "private": {"type": "boolean"}}, ["name"]),
                           habit_add, category="health", skill_callable=False))
