"""Basil → Memory → What I keep: every kind of data Basil stores, how much, from when to when, and where.

Delete-by-kind takes two taps: the first arms it and returns a one-time token good for 60 seconds, the second
spends the token. Only the HUD's REST routes reach this module (no model tool, no voice, no scheduler), so
nothing automated can wipe a kind. Test traffic ("zz-test…" sessions) never counts as the user's conversations.
Export hands back the rows as JSON, minus embedding blobs.
"""
from __future__ import annotations

import secrets
import time
from datetime import date, datetime
from pathlib import Path
from typing import Any

from . import chainlog
from .cos._extra import extra

ARM_SECONDS = 60
NOTES_DIR = "notes"

# key → table, time column, whether that column is epoch seconds, label, what, extra WHERE, deletable, note
KINDS: dict[str, dict[str, Any]] = {
    "memories": {"table": "memories", "time": "created_at", "epoch": True, "label": "Memories",
                 "what": "What you told Basil and what he noticed (stated and inferred), with his guesses.",
                 "note": "Mind-map nodes made from them are archived too."},
    "conversations": {"table": "episodes", "time": "ts", "epoch": True, "label": "Conversations",
                      "what": "Every message between you and Basil, by session.",
                      "where_sql": "session NOT LIKE 'zz-test%'"},
    "inbox": {"table": "inbox_items", "time": "created_at", "epoch": True, "label": "Inbox items",
              "what": "Mail Basil triaged: sender, subject, a snippet, his summary and proposals.",
              "note": "The next mail scan reads recent mail again."},
    "body": {"table": "body_log", "time": "date", "epoch": False, "label": "Weight and body",
             "what": "Weight, body fat and muscle by day."},
    "clients": {"table": "clients", "label": "Coaching clients", "deletable": False,
                "what": "Each client's name, stage, goal, notes and touchpoints. Removing a client on Plan removes "
                        "their form link, report words and testimonials too."},
    "people": {"table": "people", "time": "created_at", "epoch": True, "label": "People", "deletable": False,
               "what": "People you know: relation, birthday and notes.", "note": "Changed one at a time with Basil."},
    "person_notes": {"table": "person_notes", "time": "day", "epoch": False, "label": "Notes about people",
                     "deletable": False, "what": "Gift ideas, talks and moments kept on a person's card."},
    "phone": {"table": "settings", "where_sql": "key = 'phone.log'", "label": "Calls and texts log",
              "deletable": False, "what": "Calls and texts Basil placed: names, numbers and what a text said."},
    "page_readings": {"table": "settings", "where_sql": "key LIKE 'vault.read:%'", "label": "Scanned-page readings",
                      "deletable": False, "what": "The words read from scanned pages, such as insurance "
                                                  "papers."},
    "logs": {"table": None, "folders": ["logs"], "label": "Logs", "deletable": False,
             "what": "Basil's own log files, which can quote what was heard or typed.",
             "note": "Kept as files: delete them from that folder."},
    "request_stats": {"table": "request_stats", "time": "day", "epoch": False, "label": "Request measurement",
                      "what": "Daily counts of how requests went, only while Settings has it on. No words; 7 days."},
    "health": {"table": "health_daily", "also": ("body_log",), "time": "date", "epoch": False, "label": "Health days",
               "what": "One row a day: sleep, resting heart rate, HRV, steps, body battery, stress.",
               "note": "Garmin sync refills recent weeks on its next round."},
    "workouts": {"table": "workouts", "also": ("logged_workouts",), "time": "date", "epoch": False,
                 "label": "Workouts",
                 "what": "Each workout's date, kind, length, heart rate and calories, and the runs and holds you "
                         "logged by voice or text.",
                 "note": "Garmin sync refills recent weeks on its next round."},
    "lifts": {"table": "lift_sets", "time": "day", "epoch": False, "label": "Lift sets",
              "what": "Sets you logged: exercise, weight and reps, for progression."},
    "food": {"table": "food_log", "time": "date", "epoch": False, "label": "Food log",
             "what": "What you ate and its macros."},
    "house": {"table": "actions", "time": "ts", "epoch": True, "label": "House events",
              "what": "Each device change (lights, locks, garage, thermostat) and who made it."},
    "senses": {"table": "sense_events", "time": "at", "epoch": True, "label": "How the home is lived in",
               "what": "While noticing is on: motion, doors, lights, plugs, this PC in use or idle, and the phone home "
                       "or away. 60 days. Never locks, the garage, the alarm or cameras."},
    "notices": {"table": "notifications", "time": "ts", "epoch": True, "label": "Notices",
                "what": "Every heads-up and notice Basil showed, spoke or held for quiet hours."},
    "notes": {"table": None, "label": "Notes", "deletable": False,
              "what": "Notes Basil wrote for you as files in his workspace.",
              "note": "Kept as files: delete single notes from the workspace folder."},
    # kept as files in the data folder: counted and listed here, removed from the folder itself
    "recordings": {"table": None, "folders": ["voice_tests", "voice_samples"], "label": "Recordings", "deletable": False,
                   "what": "Sound files and what was heard: the desk mic's newest clips (they can include anyone in the "
                           "room), voice tests and voice samples.",
                   "note": "Kept as files: delete them from those folders."},
    "pictures": {"table": None, "folders": ["home_photos", "scans"], "label": "Photos and scans", "deletable": False,
                 "what": "House photos and the documents you scanned.",
                 "note": "Kept as files: delete them from those folders."},
    "papers": {"table": None, "folders": ["records"], "label": "Filed records", "deletable": False,
               "what": "Records filed for you, such as forms and signed papers.",
               "note": "Kept as files: delete them from that folder."},
    "briefings": {"table": None, "folders": ["briefings"], "label": "Spoken briefings", "deletable": False,
                  "what": "Audio of the morning briefings.",
                  "note": "Kept as files: delete them from that folder."},
}
KINDS.update(extra("keep.kinds", {}))


def _day(value: Any, epoch: bool) -> str:
    if value in (None, ""):
        return ""
    if epoch:
        try:
            return datetime.fromtimestamp(float(value)).date().isoformat()
        except (TypeError, ValueError, OSError):
            return ""
    return str(value)[:10]


class Keep:
    skip: tuple[str, ...] = ()  # kinds a new install does not list while empty

    def __init__(self, db: Any, workspace_dir: str | Path, db_path: str | Path = "data/basil.db",
                 now: Any = time.time) -> None:
        self.db = db
        self.workspace = Path(workspace_dir)
        self.db_path = str(db_path)
        self.now = now
        self._armed: dict[str, tuple[str, float]] = {}
        self.on_conversations: Any = None  # clears the copies (summaries, live history, clip words), set by the app

    # ------------------------------------------------------------------ reading
    def _exists(self, table: str) -> bool:
        return self.db.one("SELECT name FROM sqlite_master WHERE type='table' AND name=?", (table,)) is not None

    def _where(self, spec: dict[str, Any]) -> str:
        return f" WHERE {spec['where_sql']}" if spec.get("where_sql") else ""

    def _folders(self, key: str) -> list[Path]:
        if key == "notes":
            return [self.workspace / NOTES_DIR]
        return [Path(self.db_path).parent / name for name in KINDS[key].get("folders", [])]

    def _files(self, key: str) -> list[Path]:
        return sorted(p for folder in self._folders(key) if folder.is_dir() for p in folder.rglob("*") if p.is_file())

    def kind(self, key: str) -> dict[str, Any]:
        if key not in KINDS:
            raise KeyError(key)
        spec = KINDS[key]
        row: dict[str, Any] = {"key": key, "label": spec["label"], "what": spec["what"],
                               "note": spec.get("note", ""), "deletable": spec.get("deletable", True),
                               "count": 0, "first": "", "last": ""}
        if spec["table"] is None:
            files = self._files(key)
            days = sorted(date.fromtimestamp(p.stat().st_mtime).isoformat() for p in files)
            row.update(count=len(files), first=days[0] if days else "", last=days[-1] if days else "",
                       where=" and ".join(str(f) for f in self._folders(key)))
            return row
        table = spec["table"]
        row["where"] = f"This PC's database, table {table}"
        if not self._exists(table):
            return row
        t = spec.get("time")
        if t:
            r = self.db.one(f"SELECT COUNT(*) AS n, MIN({t}) AS lo, MAX({t}) AS hi FROM {table}{self._where(spec)}")
            row.update(count=int(r["n"] or 0), first=_day(r["lo"], spec["epoch"]), last=_day(r["hi"], spec["epoch"]))
        else:
            r = self.db.one(f"SELECT COUNT(*) AS n FROM {table}{self._where(spec)}")
            row["count"] = int(r["n"] or 0)
        return row

    def inventory(self) -> dict[str, Any]:
        kinds = [row for k in KINDS if (row := self.kind(k))["count"] or k not in self.skip]
        return {"kinds": kinds, "total": sum(k["count"] for k in kinds), "arm_seconds": ARM_SECONDS}

    def export(self, key: str) -> dict[str, Any]:
        info = self.kind(key)
        if key == "notes":
            rows = [{"path": str(p.relative_to(self.workspace)), "text": p.read_text(encoding="utf-8", errors="replace")}
                    for p in self._files(key)]
        elif KINDS[key]["table"] is None:  # a list of the files, never their contents
            rows = [{"path": str(p), "bytes": p.stat().st_size,
                     "changed": datetime.fromtimestamp(p.stat().st_mtime).isoformat(timespec="seconds")}
                    for p in self._files(key)]
        elif self._exists(KINDS[key]["table"]):
            spec = KINDS[key]
            rows = self.db.query(f"SELECT * FROM {spec['table']}{self._where(spec)}")
            for r in rows:
                for col, val in list(r.items()):
                    if isinstance(val, (bytes, bytearray, memoryview)):
                        del r[col]  # embeddings: numbers only Basil can read
        else:
            rows = []
        return {"kind": key, "label": info["label"], "exported": datetime.fromtimestamp(self.now()).isoformat(timespec="seconds"),
                "count": len(rows), "rows": rows}

    # ------------------------------------------------------------------ deleting (two taps)
    def arm(self, key: str) -> dict[str, Any]:
        """First tap: how many rows would go, and a one-time token for the second tap."""
        info = self.kind(key)
        if not info["deletable"]:
            raise PermissionError(info["note"] or f"{info['label']} can't be deleted here")
        token = secrets.token_urlsafe(12)
        self._armed[key] = (token, self.now() + ARM_SECONDS)
        return {"kind": key, "label": info["label"], "count": info["count"], "token": token,
                "expires_in": ARM_SECONDS,
                "ask": f"Delete all {info['count']} {info['label'].lower()}? This can't be undone. Tap again to confirm."}

    def delete(self, key: str, token: str) -> dict[str, Any]:
        """Second tap: only with the token from arm(), within its minute, once."""
        armed = self._armed.pop(key, None)
        if armed is None or not token or not secrets.compare_digest(armed[0], str(token)):
            raise PermissionError("Tap delete once more first: that confirmation isn't the one Basil asked for.")
        if self.now() > armed[1]:
            raise PermissionError("That confirmation ran out. Tap delete again to start over.")
        spec = KINDS[key]
        table = spec["table"]
        if not self._exists(table):
            return {"kind": key, "deleted": 0}
        with self.db.transaction():  # all of it goes, or none of it: never half a delete
            n = self.db.execute(f"DELETE FROM {table}{self._where(spec)}").rowcount
            for other in spec.get("also", ()):  # the same kind of thing kept in a second place goes with it
                if self._exists(other):
                    self.db.execute(f"DELETE FROM {other}")
            if table in chainlog.TABLES:
                chainlog.reset(self.db, table)
            if key == "memories" and self._exists("mindmap_nodes"):
                self.db.execute("UPDATE mindmap_nodes SET status='archived' WHERE source_ref LIKE 'memory:%'")
        if key == "conversations" and self.on_conversations is not None:
            self.on_conversations()
        return {"kind": key, "label": spec["label"], "deleted": int(n or 0)}
