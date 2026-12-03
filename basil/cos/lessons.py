"""Lessons engine (BACKLOG §23): what worked and what didn't, in the user's words, brought back the next time a similar
situation starts.

Slice 1 (2026-11-29): The user files a lesson ("lesson from the move: booking the truck two weeks out worked; packing the
kitchen last didn't"), each with the situation it came from, what worked, what didn't and the mission it serves. When
a similar situation starts, the matching lessons come back: in every pre-mortem ("taking the second shift" finds the
lesson from the last schedule change), and whenever he or the brain asks ("what did I learn last time I moved?").
Matching is plain word overlap on the situation (stems, so "moving" finds "move"), no model call, nothing leaves the
PC. Only the user's own words add or delete a lesson; nothing is ever made up for him.
Later slices: offering "note a lesson?" once on each milestone moment, and a lessons tile on each mission's page.
"""
from __future__ import annotations

import json
import re
import time
from datetime import timedelta
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS lessons(
    id INTEGER PRIMARY KEY,
    situation TEXT NOT NULL,
    worked TEXT NOT NULL DEFAULT '',
    didnt TEXT NOT NULL DEFAULT '',
    mission TEXT NOT NULL DEFAULT '',
    day TEXT NOT NULL,
    created_at REAL NOT NULL
);
"""
AWAIT_DAYS = 14
MILESTONES_KEY = "milestones.seen"  # cos/milestones.py: {key: the day it was marked}
_WORD = re.compile(r"[a-z0-9][a-z0-9'-]*")
_STOP = {"the", "a", "an", "to", "of", "and", "or", "i", "my", "me", "we", "it", "in", "on", "at", "for", "with",
         "from", "about", "last", "time", "what", "did", "do", "learn", "learned", "lesson", "lessons", "when", "is",
         "was", "this", "that", "next", "be", "get", "got", "going", "start", "starting", "again", "new", "up"}


def _stem(w: str) -> str:
    for suf in ("ing", "ers", "er", "ed", "es", "s"):
        if len(w) - len(suf) >= 3 and w.endswith(suf):
            w = w[: -len(suf)]
            break
    return w[:-1] if len(w) > 3 and w.endswith("e") else w


def words(text: str) -> set[str]:
    return {_stem(w) for w in _WORD.findall(str(text or "").lower()) if w not in _STOP and len(w) > 2}


def _clean(text: Any, n: int) -> str:
    return " ".join(str(text or "").split())[:n]


class Lessons:
    def __init__(self, db: Any, clock: Any) -> None:
        self.db, self.clock = db, clock
        self.db.conn.executescript(SCHEMA)

    def add(self, situation: str, worked: str = "", didnt: str = "", mission: str = "") -> dict[str, Any]:
        situation = _clean(situation, 200)
        worked, didnt = _clean(worked, 400), _clean(didnt, 400)
        if len(situation) < 3:
            raise ValueError("what situation is the lesson from?")
        if not (worked or didnt):
            raise ValueError("what worked, or what didn't?")
        cur = self.db.execute(
            "INSERT INTO lessons(situation, worked, didnt, mission, day, created_at) VALUES(?,?,?,?,?,?)",
            (situation, worked, didnt, _clean(mission, 60), self.clock.now().date().isoformat(), time.time()))
        return self.get(int(cur.lastrowid))

    def get(self, lesson_id: int) -> dict[str, Any]:
        return self.db.one("SELECT id, situation, worked, didnt, mission, day FROM lessons WHERE id=?", (lesson_id,))

    def recent(self, limit: int = 10) -> list[dict[str, Any]]:
        return self.db.query("SELECT id, situation, worked, didnt, mission, day FROM lessons "
                             "ORDER BY created_at DESC, id DESC LIMIT ?", (max(1, min(int(limit), 50)),))

    def relevant(self, situation: str, limit: int = 3, mission: str = "") -> list[dict[str, Any]]:
        """Lessons from a similar situation: the situation's words count double, what worked or didn't once, the
        same mission adds one; best match first, newest breaking ties. Nothing shares a word: nothing comes back."""
        want = words(situation)
        if not want:
            return []
        scored = []
        for r in self.db.query("SELECT id, situation, worked, didnt, mission, day, created_at FROM lessons"):
            score = 2 * len(want & words(r["situation"])) + len(want & words(f"{r['worked']} {r['didnt']}"))
            if score and mission and r["mission"] == mission:
                score += 1
            if score >= 2:  # one shared word in the notes alone is too thin to bring a lesson back
                scored.append((score, r["created_at"], r))
        scored.sort(key=lambda s: (-s[0], -s[1]))
        return [{k: v for k, v in r.items() if k != "created_at"} for _, _, r in scored[:limit]]

    def delete(self, lesson_id: int) -> bool:
        return self.db.execute("DELETE FROM lessons WHERE id=?", (int(lesson_id),)).rowcount > 0

    def awaiting(self, days: int = AWAIT_DAYS) -> list[dict[str, str]]:
        """Milestones from the last two weeks (a plan step, move-in, every candidacy form filed) with no lesson filed
        since that shares a word with them: what Basil can offer to capture while it's fresh. Lift PRs aren't
        situations, so they're left out."""
        try:
            seen = json.loads(self.db.get_setting(MILESTONES_KEY, "") or "{}")
        except (ValueError, AttributeError):
            return []
        if not isinstance(seen, dict):
            return []
        today = self.clock.now().date()
        since = (today - timedelta(days=days)).isoformat()
        rows = self.db.query("SELECT situation, worked, didnt, day FROM lessons WHERE day >= ?", (since,))
        out = []
        for key, day in sorted(seen.items(), key=lambda kv: str(kv[1]), reverse=True):
            label = _milestone_label(str(key))
            if not label or str(day) < since:
                continue
            want = words(label)
            if any(str(r["day"]) >= str(day) and want & words(f"{r['situation']} {r['worked']} {r['didnt']}")
                   for r in rows):
                continue
            out.append({"milestone": label, "day": str(day)})
        return out[:5]



def _milestone_label(key: str) -> str:
    if key.startswith("plan:"):
        return key[5:].strip()[:120]
    if key.startswith("move_in:"):
        return "the move into Maple Ave"
    if key == "candidacy:filed":
        return "filing every school board form"
    return ""


def line(r: dict[str, Any]) -> str:
    """One lesson as a sentence: 'From the move (Nov 2026): booking the truck early worked; packing last didn't.'"""
    bits = []
    if r.get("worked"):
        bits.append(f"{r['worked'].rstrip('.')} worked")
    if r.get("didnt"):
        bits.append(f"{r['didnt'].rstrip('.')} didn't")
    return f"From {r['situation'].rstrip('.')} ({r['day']}): " + "; ".join(bits) + "."


def spoken(rows: list[dict[str, Any]], situation: str) -> str:
    if not rows:
        return f"You haven't filed a lesson that matches {situation.strip() or 'that'} yet."
    return " ".join(line(r) for r in rows[:2])


def register_lesson_tools(registry: Any, lessons: Lessons) -> None:
    from ..security import PERSON_SOURCES
    from ..skills.registry import Tool, obj_schema

    def person(c: Any) -> bool:
        return getattr(c, "source", "") in PERSON_SOURCES

    async def note(a: dict[str, Any], c: Any) -> Any:
        if not person(c):
            return {"error": "lessons are filed only from the user's own words"}
        try:
            return {"filed": lessons.add(a.get("situation", ""), a.get("worked", ""), a.get("didnt", ""),
                                         a.get("mission", "")),
                    "note": "Filed in his words. It comes back in pre-mortems and when a similar situation starts."}
        except ValueError as exc:
            return {"error": str(exc)}

    async def recall(a: dict[str, Any], c: Any) -> Any:
        situation = str(a.get("situation") or "")
        rows = lessons.relevant(situation, 3) if situation.strip() else lessons.recent(5)
        out: dict[str, Any] = {"lessons": rows, "spoken": spoken(rows, situation),
                               "note": "The user's own lessons, quoted, never embellished. If none match, say so; don't "
                                       "invent one."}
        if not situation.strip():
            waiting = lessons.awaiting()
            if waiting:
                out["awaiting"] = waiting
                out["note"] += (" 'awaiting' are recent milestones with no lesson yet: you may ask once what worked "
                                "and what didn't, and file only what he says.")
        return out

    async def forget(a: dict[str, Any], c: Any) -> Any:
        if not person(c):
            return {"error": "lessons are deleted only from the user's own words"}
        return {"deleted": lessons.delete(int(a.get("id") or 0))}

    registry.register(Tool(
        "lesson_note",
        "File a lesson the user states after something finishes or goes sideways: the situation it's from, what worked, what "
        "didn't, and optionally the mission id. Only from the user's own words ('lesson from the move: booking the truck "
        "early worked, packing the kitchen last didn't'); never write one he didn't say.",
        obj_schema({"situation": {"type": "string", "maxLength": 200}, "worked": {"type": "string", "maxLength": 400},
                    "didnt": {"type": "string", "maxLength": 400}, "mission": {"type": "string"}}, ["situation"]),
        note, category="memory"))
    registry.register(Tool(
        "lessons",
        "The user's own lessons that match a situation he's starting ('what did I learn last time I moved?', 'any lessons "
        "for collecting signatures?'), best match first; no situation lists the latest. Check this when he starts "
        "something he's done before.",
        obj_schema({"situation": {"type": "string", "maxLength": 200}}), recall, category="memory"))
    registry.register(Tool(
        "lesson_delete", "Delete one of the user's lessons by id, only when he asks.",
        obj_schema({"id": {"type": "integer"}}, ["id"]), forget, category="memory"))
