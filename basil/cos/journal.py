"""Mission journal (BACKLOG §23): each mission's running log of decisions, wins and setbacks, newest first.

Two of Basil's own stores fill it, nothing made up: the captain's log keeps one line per mission per day (its
metric against the day before), sorted here into a win, a setback or plain progress by its words; and the
decision log, where a decision whose words point at a mission ("filing the papers in person", "pricing coaching
at $60") joins that mission's journal; the staff's finished reports, the same way; and lessons the user states in chat
("lesson learned: get signatures at the library, not door to door"), from his own turns only. Plain code, no
model call.
"""
from __future__ import annotations

import re
from typing import Any

from .network import MISSION_NAMES, mission_for

# The user stating a lesson in his own words: "lesson learned: …", "next time I'll …", "note to self …", "what worked
# was …", "never again …", "I learned …". Only his own turns, never Basil's.
LESSON = re.compile(r"\b(?:lesson(?:s)? learned|the lesson (?:is|was)|i(?:'ve)? learned|learned the hard way|"
                    r"next time,? i(?:'ll| will| should| need to)?|note to self|what worked was|"
                    r"what didn'?t work was|never again|won'?t make that mistake)\b", re.I)
SETBACK = re.compile(r"\b(?:behind|at risk|slipped|missed|down|fell|short|overdue|lost)\b", re.I)
WIN = re.compile(r"\b(?:on track|ahead|hit|done|up|reached|met|filed|signed|won|new best|record)\b", re.I)


def kind_of(line: str) -> str:
    if SETBACK.search(line):
        return "setback"
    return "win" if WIN.search(line) else "progress"


def which_mission(text: str) -> str | None:
    """A mission id from an id, a mission's name, or words about it ("the campaign", "coaching")."""
    t = str(text or "").strip().lower()
    if t in MISSION_NAMES:
        return t
    for mid, name in MISSION_NAMES.items():
        if t and t in name.lower():
            return mid
    return mission_for(t)


def _first_sentence(text: str, cap: int = 200) -> str:
    s = " ".join(str(text or "").split())
    m = re.match(r"(.+?[.!?])(?:\s|$)", s)
    return (m.group(1) if m else s)[:cap]


class MissionJournal:
    def __init__(self, captainslog: Any = None, decisions: Any = None, db: Any = None, tz: Any = None) -> None:
        self.captainslog = captainslog
        self.decisions = decisions
        self.db = db  # staff_work: the staff's finished reports
        self.tz = tz
        self.calls: Any = None  # call notes filed under a mission (cos/callnotes.py), set by the app

    def _staff(self, mid: str) -> list[dict[str, Any]]:
        if self.db is None:
            return []
        from datetime import datetime

        try:
            rows = self.db.query("SELECT employee, task, report, finished_at FROM staff_work WHERE report != '' "
                                 "AND finished_at IS NOT NULL ORDER BY finished_at DESC LIMIT 100")
        except Exception:  # noqa: BLE001  (no staff table on a fresh database)
            return []
        out = []
        for r in rows:
            if mission_for(f"{r['task']} {r['report']}") != mid:
                continue
            day = datetime.fromtimestamp(float(r["finished_at"]), self.tz).date().isoformat()
            out.append({"day": day, "kind": "staff report", "source": str(r["employee"]).title(),
                        "text": f"{str(r['employee']).title()}: {_first_sentence(r['report'])}"})
        return out

    def _lessons(self, mid: str) -> list[dict[str, Any]]:
        """Lessons the user said in chat about this mission: the sentence holding the lesson, from his own turns."""
        if self.db is None:
            return []
        from datetime import datetime

        try:
            rows = self.db.query("SELECT ts, content FROM episodes WHERE role='user' AND session NOT LIKE 'zz-test%' "
                                 "ORDER BY id DESC LIMIT 2000")
        except Exception:  # noqa: BLE001
            return []
        out, seen = [], set()
        for r in rows:
            text = " ".join(str(r["content"] or "").split())
            if not LESSON.search(text):
                continue
            sentences = re.split(r"(?<=[.!?])\s+", text)
            hit = next((s for s in sentences if LESSON.search(s)), text)[:240]
            if mission_for(hit) != mid and mission_for(text) != mid:
                continue
            key = re.sub(r"[^a-z0-9 ]", "", hit.lower()).strip()
            if key in seen:
                continue
            seen.add(key)
            day = datetime.fromtimestamp(float(r["ts"]), self.tz).date().isoformat()
            out.append({"day": day, "kind": "lesson", "text": hit, "source": "you, in chat"})
            if len(out) >= 20:
                break
        return out

    def entries(self, mission: str, limit: int = 20) -> dict[str, Any]:
        mid = which_mission(mission)
        if mid is None:
            raise ValueError(f"which mission? {', '.join(MISSION_NAMES.values())}")
        rows: list[dict[str, Any]] = []
        if self.captainslog is not None:
            for e in self.captainslog.mission_journal(mid, limit=limit):
                rows.append({"day": e["day"], "kind": kind_of(e["line"]), "text": e["line"], "source": "captain's log"})
        if self.decisions is not None:
            for d in self.decisions.recent(50):
                if mission_for(f"{d.get('what', '')} {d.get('why', '')} {d.get('topic', '')}") == mid:
                    why = f" (why: {d['why']})" if d.get("why") else ""
                    rows.append({"day": d["day"], "kind": "decision", "text": f"{d['what']}{why}",
                                 "source": "decision log"})
        rows += self._staff(mid)
        rows += self._lessons(mid)
        if self.calls is not None:
            try:
                rows += self.calls.journal_rows(mid)
            except Exception:  # noqa: BLE001  (a call-notes hiccup never empties the journal)
                pass
        rows.sort(key=lambda r: (r["day"], r["kind"] in ("decision", "lesson")), reverse=True)
        rows = rows[:limit]
        counts = {k: sum(1 for r in rows if r["kind"] == k)
                  for k in ("decision", "lesson", "win", "setback", "progress", "staff report")}
        return {"mission": MISSION_NAMES[mid], "id": mid, "entries": rows, "counts": counts,
                "note": "" if rows else f"Nothing in the {MISSION_NAMES[mid]} journal yet: it fills from the 10 PM "
                                         "captain's log, the decisions you log and lessons you mention in chat."}


def register_journal_tools(registry: Any, journal: MissionJournal) -> None:
    from ..skills.registry import Tool, obj_schema

    async def mission_journal(a: dict[str, Any], c: Any) -> Any:
        return journal.entries(str(a.get("mission") or ""), int(a.get("limit") or 20))

    registry.register(Tool("mission_journal", "A mission's running journal, newest first: decisions the user logged about "
                                              "it, lessons he stated in chat, staff reports, and each day's wins, "
                                              "setbacks and progress from the captain's log. "
                                              "Use for \"how's the campaign been going?\" or \"what have I decided "
                                              "about coaching?\".",
                           obj_schema({"mission": {"type": "string", "description": "school board, coaching, "
                                                   "Maple Ave or strength"},
                                       "limit": {"type": "integer"}}, ["mission"]),
                           mission_journal, category="info", timeout_s=10))
