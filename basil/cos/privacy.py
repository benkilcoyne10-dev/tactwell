"""Privacy dashboard: what Basil keeps on this PC, what leaves it and to whom, and forget.

Counts come straight from the database and the data folders; destinations come from the outbound map (hosts
only, so "what is sent" is a description of what each integration sends, written here by hand).

Forget covers the two stores Basil never rebuilds from somewhere else: conversations and the pain journal. Mail
and health re-sync from Google and Garmin, and saved facts are forgotten one at a time on the Memory page. It is
a button on the user's screen only: no tool is registered, so no model turn can call it.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from datetime import date, datetime
from pathlib import Path
from typing import Any

from .. import atomic
from ..memory.learning import mentions

log = logging.getLogger(__name__)

_ASK = re.compile(r"^(?:basil[, ]+)?(?:what do you (?:keep|store|know you keep) (?:about|on) me|"
                  r"what leaves (?:this|my) (?:pc|computer)|privacy report)$")

# key, label, table, time column, "ts" = epoch seconds, tables forget empties (none: not forgettable here)
STORES: tuple[tuple[str, str, str, str, str, tuple[str, ...]], ...] = (
    ("conversations", "Conversations", "episodes", "ts", "ts", ("episodes",)),
    ("memories", "Saved facts", "memories", "created_at", "ts", ()),
    ("mail", "Mail summaries", "inbox_items", "created_at", "ts", ()),
    ("health", "Days of health data", "health_daily", "date", "day", ()),
    ("workouts", "Workouts", "workouts", "date", "day", ()),
    ("pain", "Pain ratings", "pain_log", "day", "day", ("pain_log",)),
    ("recovery", "Sauna, cold and ruck entries", "pain_tags", "day", "day", ("pain_tags",)),
    ("players", "Player notes", "player_notes", "created_at", "ts", ("player_notes",)),
    ("automations", "House rules", "automations", "updated", "ts", ("automations",)),
    ("automation_runs", "House rule history", "automation_runs", "at", "ts", ("automation_runs",)),
    ("doc_drafts", "Document drafts waiting for review", "doc_drafts", "created_at", "ts", ("doc_drafts",)),
    ("automation_events", "House events kept for trying rules", "automation_events", "at", "ts", ("automation_events",)),
    ("notices", "Notices", "notifications", "ts", "ts", ()),
)
FOLDERS = (
    ("voice_tests", "Recorded mic clips for audio tests"),
    ("voice_samples", "Voice samples"),
    ("briefings", "Spoken briefings"),
    ("home_photos", "Home photos"),
    ("workspace", "Files Basil wrote"),
    ("backups", "Database backups"),
    ("snapshots", "Code snapshots"),
    ("logs", "Logs"),
)
# host suffix, who it is, what goes there
DESTINATIONS = (
    ("anthropic.com", "Claude", "What you ask with the context to answer it; speech heard near a mic, to judge "
                                "whether it was for Basil; new mail, to sort it; pictures you have Basil look at; and "
                                "staff work, which can include health records"),
    ("elevenlabs.io", "ElevenLabs", "The words Basil speaks aloud"),
    ("gmail.googleapis.com", "Gmail", "Mail requests, signed in as you"),
    ("api.github.com", "GitHub", "Tactwell's public stars and downloads"),
    ("github.com", "GitHub", "whether the links in Tactwell's README still answer"),
    ("tactwell.amplify.app", "Tactwell's site", "Nothing about you: which version the download page offers"),
    ("hn.algolia.com", "Hacker News", "The word \"tactwell\", to find public mentions"),
    ("googleapis.com", "Google", "Calendar, sign-in and phone notifications"),
    ("gstatic.com", "Google", "A check that the internet is up"),
    ("garmin.com", "Garmin", "Sign-in and health downloads"),
    ("spotify.com", "Spotify", "Playback control and what you ask to play"),
    ("open-meteo.com", "Open-Meteo", "A location, to get its forecast"),
    ("huggingface.co", "Hugging Face", "Speech model downloads"),
)
LEFTOVER = "Database backups keep earlier copies until they rotate out."


def destination(host: str) -> tuple[str, str] | None:
    h = host.lower()
    for suffix, who, what in DESTINATIONS:
        if h == suffix or h.endswith("." + suffix):
            return who, what
    return None


class Privacy:
    skip: tuple[str, ...] = ()  # stores a new install does not list while empty

    def __init__(self, db: Any, data_dir: Path | str, outbound: Any = None, search: Any = None) -> None:
        self.db, self.data_dir, self.outbound, self.search = db, Path(data_dir), outbound, search
        self.drop_history: Any = None  # (term or None): the brain's live history goes too, set by the app

    def stores(self) -> list[dict[str, Any]]:
        out = []
        for key, label, table, column, kind, forget in STORES:
            if not self.db.one("SELECT 1 AS x FROM sqlite_master WHERE type='table' AND name=?", (table,)):
                continue
            row = self.db.one(f"SELECT COUNT(*) AS n, MIN({column}) AS first FROM {table}")
            first = row["first"]
            if first is not None:
                first = (datetime.fromtimestamp(float(first)).date() if kind == "ts"
                         else date.fromisoformat(str(first)[:10])).isoformat()
            if key in self.skip and not row["n"]:
                continue
            out.append({"key": key, "label": label, "count": int(row["n"]), "since": first,
                        "forgettable": bool(forget)})
        return out

    def folders(self) -> list[dict[str, Any]]:
        out = []
        for name, label in FOLDERS:
            files, size = 0, 0
            for root, _dirs, names in os.walk(self.data_dir / name):
                for n in names:
                    try:
                        size += os.path.getsize(os.path.join(root, n))
                        files += 1
                    except OSError:
                        pass  # rotated away while counting
            if files:
                out.append({"key": name, "label": label, "files": files, "mb": round(size / 1_048_576, 1)})
        return out

    def leaves(self) -> list[dict[str, Any]]:
        """Outside services the map has seen, one row each; anything unnamed is listed by host."""
        hosts = (self.outbound.snapshot()["hosts"] if self.outbound is not None else [])
        known: dict[tuple[str, str], int] = {}
        other: list[str] = []
        for r in hosts:
            if r.get("local"):
                continue
            hit = destination(r["host"])
            if hit:
                known[hit] = known.get(hit, 0) + int(r.get("count") or 0)
            else:
                other.append(r["host"])
        rows = [{"who": who, "what": what, "requests": n} for (who, what), n in
                sorted(known.items(), key=lambda kv: -kv[1])]
        if other:
            rows.append({"who": f"{len(other)} other site{'' if len(other) == 1 else 's'}",
                         "what": "Pages Basil reads for watches and radars: " + ", ".join(sorted(other)),
                         "requests": None})
        return rows

    async def report(self) -> dict[str, Any]:
        folders = await asyncio.to_thread(self.folders)  # a disk walk: never on Basil's loop
        return {"stores": self.stores(), "folders": folders, "leaves": self.leaves(), "note": LEFTOVER}

    def answer(self, text: str) -> str | None:
        t = re.sub(r"\s+", " ", str(text or "").strip().lower().rstrip("!.?"))
        if not _ASK.match(t):
            return None
        names = [r["who"] for r in self.leaves()]
        gone = f" Things leave this PC for {', '.join(names)}." if names else " I haven't recorded anything leaving it."
        kept = ", ".join(f"{s['label'].lower()}: {s['count']:,}" for s in self.stores() if s["count"])
        return (f"On this PC I keep {kept}." if kept else "I'm not keeping any history yet.") + gone + \
            " The Systems page has the full list."

    def forget(self, key: str) -> int:
        """Empty one forgettable store. Returns how many entries went."""
        match = next((s for s in STORES if s[0] == key and s[5]), None)
        if match is None:
            raise ValueError("that one can't be forgotten from here")
        gone = int(self.db.one(f"SELECT COUNT(*) AS n FROM {match[2]}")["n"])
        for table in match[5]:
            self.db.execute(f"DELETE FROM {table}")
        if key == "conversations":
            self.forget_traces()
        self.db.scrub()
        return gone

    def forget_traces(self, term: str | None = None) -> None:
        """The copies of what was said, besides the history itself: summaries, the live history and the words kept
        with mic clips, and the automatic clips themselves. All of them, or (``term``) the ones that mention it."""
        if term is None:
            if self.db.one("SELECT 1 AS x FROM sqlite_master WHERE type='table' AND name='memories'"):
                self.db.execute("DELETE FROM memories WHERE kind='episode_summary'")
            if self.search is not None:
                self.search.reset()  # ids start over, so the old vectors must go with them
        if self.drop_history is not None:
            self.drop_history(term)
        if term is None:  # the mic's own ring of recent clips; recordings made on purpose stay
            for clip in (self.data_dir / "voice_tests" / "live").glob("*.wav"):
                try:
                    clip.unlink(missing_ok=True)
                except OSError:
                    log.warning("couldn't delete a mic clip", exc_info=True)
        for index in (self.data_dir / "voice_tests").rglob("index.jsonl"):
            try:
                _blank_heard(index, term)
            except (OSError, UnicodeError):
                log.warning("couldn't clear the heard words in %s", index, exc_info=True)

    async def on_forgotten(self, event: Any) -> None:
        """"Forget about X" (the bus's memory.forgotten)."""
        term = str((getattr(event, "data", None) or {}).get("forgot") or "").strip()
        if term:
            self.forget_traces(term)


def _blank_heard(index: Path, term: str | None) -> None:
    out, changed = [], False
    for raw in index.read_text(encoding="utf-8").splitlines():
        try:
            row = json.loads(raw)
        except ValueError:
            row = None
        heard = str(row.get("heard") or "") if isinstance(row, dict) else ""
        if heard and (term is None or mentions(term, heard)):
            raw, changed = json.dumps({**row, "heard": ""}), True
            if index.parent.name == "live" and row.get("file"):
                (index.parent / Path(str(row["file"])).name).unlink(missing_ok=True)
        out.append(raw)
    if changed:
        atomic.write_text(index, "\n".join(out) + "\n")
