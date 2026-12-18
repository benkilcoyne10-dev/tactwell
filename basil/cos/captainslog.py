"""Captain's log: five lines a day, written at 10 PM from real data.

Each line comes from one of Basil's own stores, and a line whose store has nothing for the day is left out rather
than padded: missions (each metric's reading against the day before, from the missions history), training and
focus (workouts and lift sets, finished focus blocks, the night shift), mail (what came in, what still needs the user),
decisions (the decision log), and what slipped (missions behind or at risk at the end of the day).

Plain templates, never a model call, so it's free and it can't make anything up. Entries are kept in SQLite, one
per day, searchable from Memory and by voice ("what did I do last Tuesday?"); the per-mission lines are kept apart
so each mission's journal can read its own history.

The user can also dictate their own entry (Dec 3): "captain's log, ..." in one breath, or "captain's log", then talk after
"Go ahead." His words are stored as he said them, in their own table, so the 10 PM write never replaces them.
"""
from __future__ import annotations

import json
import logging
import re
import time as _time
from datetime import date, datetime, time, timedelta
from typing import Any

from ..voice import audio

log = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS captains_log(
    day TEXT PRIMARY KEY,
    lines TEXT NOT NULL DEFAULT '[]',
    missions TEXT NOT NULL DEFAULT '{}',
    text TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS captains_log_notes(
    day TEXT NOT NULL,
    text TEXT NOT NULL,
    created_at REAL NOT NULL
);
"""
GO_AHEAD, LOGGED, DROPPED = "Go ahead.", "Logged.", "Okay, nothing logged."
PENDING_S = 120.0  # how long "Go ahead." waits for the entry
_DICTATE = re.compile(r"^\s*(?:(?:hey |ok |okay )?basil[,.! ]+)?(?:(?:start|record|take|begin) (?:a |my |the )?)?"
                      r"captain'?s?'? log\b[\s,.:;!?-]*(.*)$", re.IGNORECASE | re.DOTALL)
_NEVER_MIND = re.compile(r"^(?:basil[, ]+)?(?:never ?mind|cancel(?: that| it)?|stop|forget it)[.!]?$", re.IGNORECASE)
WRITE_AT = time(22, 0)
HIST_KEY = "missions.history"
DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
_ASK = re.compile(r"^(?:basil[, ]+)?(?:what did i (?:do|get done)|how did (?:my day|i do)|"
                  r"(?:read me )?(?:the )?captain'?s log(?: for)?)\s*(?P<when>.*?)\??$")


def _fmt(v: float) -> str:
    return f"{v:g}"


def _label(d: date) -> str:
    return f"{d:%a} {d:%b} {d.day}"


def parse_day(words: str, today: date) -> date | None:
    """'yesterday', 'today', 'last tuesday', 'on monday', 'nov 24', 'november 24th', '2026-11-24'; None otherwise."""
    w = re.sub(r"\s+", " ", (words or "").strip().lower().rstrip("?.!"))
    w = re.sub(r"^(?:on|for) ", "", w)
    if w in ("", "today", "tonight"):
        return today
    if w in ("yesterday", "last night"):
        return today - timedelta(days=1)
    m = re.fullmatch(r"(?:last |this past |on )?(" + "|".join(DAYS) + r")", w)
    if m:
        back = (today.weekday() - DAYS.index(m.group(1))) % 7 or 7
        return today - timedelta(days=back)
    m = re.fullmatch(r"(" + "|".join(MONTHS) + r")[a-z]*\.? (\d{1,2})(?:st|nd|rd|th)?", w)
    if m:
        d = date(today.year, MONTHS.index(m.group(1)) + 1, int(m.group(2)))
        return d if d <= today else date(today.year - 1, d.month, d.day)
    try:
        return date.fromisoformat(w)
    except ValueError:
        return None


class CaptainsLog:
    def __init__(self, db: Any, clock: Any, missions: Any = None, *, kpis: Any = None, focus: Any = None,
                 decisions: Any = None, nightshift: Any = None) -> None:
        self.db, self.clock, self.missions = db, clock, missions
        self.kpis, self.focus, self.decisions, self.nightshift = kpis, focus, decisions, nightshift
        self.db.conn.executescript(SCHEMA)
        self._pending_until = 0.0

    # ------------------------------------------------------------------ the user's own words
    def _notes(self, day: str) -> list[str]:
        return [r["text"] for r in self.db.query(
            "SELECT text FROM captains_log_notes WHERE day=? ORDER BY created_at", (day,))]

    def add_note(self, words: str) -> None:
        now = self.clock.now()
        day = (now - timedelta(hours=4)).date()  # dictated at 1 AM: still the day before's log
        self.db.execute("INSERT INTO captains_log_notes(day, text, created_at) VALUES(?,?,?)",
                        (day.isoformat(), words[:4000], _time.time()))
        if day != now.date() and self.get(day) is None:
            self.write(day)

    def dictate(self, text: str, person: bool) -> str | None:
        """"Captain's log, ..." saves the words; a bare "captain's log" makes the next thing said the entry."""
        if not person:  # only the user writes in their own log
            return None
        words = str(text or "").strip()
        m = _DICTATE.match(words)
        waiting = _time.monotonic() < self._pending_until
        if m:
            words = m.group(1).strip()
            if words and parse_day(words, self.clock.now().date()) is not None:
                return None  # "captain's log for yesterday" asks to hear it
        elif not waiting:
            return None
        elif _NEVER_MIND.match(words):
            self._listen(0.0)
            return DROPPED
        words = re.sub(r"[\s,.]*\bend (?:of )?log[.!]?$", "", words, flags=re.IGNORECASE).strip()
        if not words:
            self._listen(PENDING_S)
            return GO_AHEAD
        self._listen(0.0)
        self.add_note(words)
        return LOGGED

    def _listen(self, seconds: float) -> None:
        self._pending_until = _time.monotonic() + seconds if seconds else 0.0
        audio.long_take(seconds)  # the desk mic stops cutting him off at 15 s while he dictates

    # ------------------------------------------------------------------ the day's lines, from real data
    def _mission_lines(self, day: date) -> tuple[list[str], dict[str, str], list[str]]:
        """(moved, per-mission lines, slipped) for ``day``."""
        moved, per, slipped = [], {}, []
        try:
            hist = json.loads(self.db.get_setting(HIST_KEY, "") or "{}")
        except ValueError:
            hist = {}
        rows = []
        if self.missions is not None:
            try:
                rows = list(self.missions.board().get("missions", []))
            except Exception:  # noqa: BLE001
                log.debug("captainslog: board failed", exc_info=True)
        for r in rows:
            mid = str(r.get("id"))
            days = hist.get(mid) if isinstance(hist, dict) and isinstance(hist.get(mid), dict) else {}
            if day.isoformat() not in days:
                continue
            before = sorted(k for k in days if k < day.isoformat())
            if not before:
                continue
            try:
                now_v, was = float(days[day.isoformat()]), float(days[before[-1]])
            except (TypeError, ValueError):
                continue
            delta = now_v - was
            if delta:
                text = f"{r.get('name', mid)} {'+' if delta > 0 else '−'}{_fmt(abs(delta))} {r.get('unit', '')}".rstrip() + f" ({_fmt(now_v)})"
                moved.append(text)
                per[mid] = text
        if day == self.clock.now().date():
            for r in rows:
                if r.get("status") in ("behind", "at_risk"):
                    word = "at risk" if r["status"] == "at_risk" else "behind"
                    slipped.append(f"{r.get('name')} is {word}")
                    per.setdefault(str(r.get("id")), f"{r.get('name')} ended the day {word}")
        return moved, per, slipped

    def _training_line(self, day: date) -> str | None:
        bits = []
        if self.kpis is not None:
            try:
                trained = bool(self.kpis._training_days(day, day))
                bits.append("trained" if trained else "no training logged")
            except Exception:  # noqa: BLE001
                log.debug("captainslog: training failed", exc_info=True)
        if self.focus is not None:
            try:
                blocks = [b for b in self.focus.history(days=8).get("blocks", [])
                          if str(b.get("start", ""))[:10] == day.isoformat()]
            except Exception:  # noqa: BLE001
                blocks = []
            if blocks:
                mins = sum(int(b.get("minutes") or 0) for b in blocks)
                what = ", ".join(str(b.get("label") or "focus")[:40] for b in blocks[:2])
                bits.append(f"{len(blocks)} focus block{'s' if len(blocks) > 1 else ''}, {mins} min ({what})")
        if self.nightshift is not None:
            try:
                n = sum(1 for j in self.nightshift.jobs()
                        if j.get("status") == "done" and str(j.get("done_at", ""))[:10] == day.isoformat())
            except Exception:  # noqa: BLE001
                n = 0
            if n:
                bits.append(f"the night shift finished {n}")
        return ("Work and training: " + "; ".join(bits)) if bits else None

    def _mail_line(self, day: date) -> str | None:
        start = datetime.combine(day, time(0, 0)).timestamp()
        end = start + 86400
        try:
            got = self.db.one("SELECT COUNT(*) AS n FROM inbox_items WHERE created_at>=? AND created_at<?", (start, end))
            needs = self.db.one("SELECT COUNT(*) AS n FROM inbox_items WHERE created_at>=? AND created_at<? AND status='open'",
                                (start, end))
        except Exception:  # noqa: BLE001 - no inbox table: no mail line
            return None
        n = int((got or {}).get("n") or 0)
        if not n:
            return None
        k = int((needs or {}).get("n") or 0)
        return f"Mail: {n} came in" + (f", {k} still need{'s' if k == 1 else ''} you" if k else ", none waiting on you")

    def _decision_line(self, day: date) -> str | None:
        try:
            rows = self.db.query("SELECT what FROM decisions WHERE day=? ORDER BY created_at", (day.isoformat(),))
        except Exception:  # noqa: BLE001
            return None
        if not rows:
            return None
        whats = [str(r["what"])[:80] for r in rows[:2]]
        more = f" (+{len(rows) - 2} more)" if len(rows) > 2 else ""
        return "Decided: " + "; ".join(whats) + more

    def compose(self, day: date) -> dict[str, Any]:
        moved, per, slipped = self._mission_lines(day)
        lines = ["Missions: " + "; ".join(moved) if moved else "Missions: no metric moved"]
        for line in (self._training_line(day), self._mail_line(day), self._decision_line(day)):
            if line:
                lines.append(line)
        if slipped:
            lines.append("Behind pace: " + "; ".join(slipped))  # neutral words, never a verdict on the user
        return {"day": day.isoformat(), "label": _label(day), "lines": lines[:5], "missions": per,
                "text": "\n".join(lines[:5]), "notes": self._notes(day.isoformat())}

    # ------------------------------------------------------------------ storage
    def write(self, day: date | None = None) -> dict[str, Any]:
        entry = self.compose(day or self.clock.now().date())
        self.db.execute("INSERT OR REPLACE INTO captains_log(day, lines, missions, text, created_at) VALUES(?,?,?,?,?)",
                        (entry["day"], json.dumps(entry["lines"]), json.dumps(entry["missions"]), entry["text"],
                         _time.time()))
        return entry

    def tick(self) -> None:
        """At or after 10 PM, today's entry once. Called from the heads-up rounds: no scheduler of its own."""
        now = self.clock.now()
        if now.time() < WRITE_AT:
            return
        try:
            if self.get(now.date()) is None:
                self.write(now.date())
        except Exception:  # noqa: BLE001
            log.debug("captainslog: write failed", exc_info=True)

    def _row(self, r: dict[str, Any]) -> dict[str, Any]:
        d = date.fromisoformat(r["day"])
        return {"day": r["day"], "label": _label(d), "lines": json.loads(r.get("lines") or "[]"),
                "missions": json.loads(r.get("missions") or "{}"), "text": r.get("text", ""),
                "notes": self._notes(r["day"])}

    def get(self, day: date) -> dict[str, Any] | None:
        r = self.db.one("SELECT * FROM captains_log WHERE day=?", (day.isoformat(),))
        return self._row(r) if r else None

    def entries(self, limit: int = 30, q: str = "") -> list[dict[str, Any]]:
        limit = max(1, min(int(limit), 365))
        if q.strip():
            like = f"%{q.strip()[:80]}%"
            rows = self.db.query("SELECT * FROM captains_log WHERE text LIKE ? OR day IN (SELECT day FROM "
                                 "captains_log_notes WHERE text LIKE ?) ORDER BY day DESC LIMIT ?", (like, like, limit))
        else:
            rows = self.db.query("SELECT * FROM captains_log ORDER BY day DESC LIMIT ?", (limit,))
        return [self._row(r) for r in rows]

    def mission_journal(self, mission_id: str, limit: int = 30) -> list[dict[str, str]]:
        """A mission's own line from each day's log, newest first (for the mission journal)."""
        out = []
        for e in self.entries(limit=365):
            line = e["missions"].get(mission_id)
            if line:
                out.append({"day": e["day"], "label": e["label"], "line": line})
            if len(out) >= limit:
                break
        return out

    # ------------------------------------------------------------------ by voice
    def answer(self, text: str) -> str | None:
        t = re.sub(r"\s+", " ", str(text or "").strip().lower().rstrip(".!"))
        m = _ASK.match(t)
        if not m:
            return None
        today = self.clock.now().date()
        day = parse_day(m.group("when"), today)
        if day is None:
            return None
        entry = self.get(day)
        if entry is None and day == today:
            entry = self.compose(today)  # today so far, not saved until 10 PM
            return f"So far today: " + ". ".join(entry["lines"]) + "." + self._said(entry)
        if entry is None:
            first = self.db.one("SELECT MIN(day) AS d FROM captains_log")
            since = f" The log starts {_label(date.fromisoformat(first['d']))}." if first and first.get("d") else ""
            return f"I don't have a captain's log for {_label(day)}.{since}"
        return f"{entry['label']}: " + ". ".join(entry["lines"]) + "." + self._said(entry)

    @staticmethod
    def _said(entry: dict[str, Any]) -> str:
        return " Your log: " + " ".join(entry["notes"]) if entry.get("notes") else ""
