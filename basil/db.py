"""SQLite database shared by memory, reminders, health and gym sessions."""
from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterable, Iterator

SCHEMA = """
CREATE TABLE IF NOT EXISTS memories(
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL,              -- fact | preference | routine | episode_summary | note
    content TEXT NOT NULL,
    tags TEXT NOT NULL DEFAULT '',
    importance REAL NOT NULL DEFAULT 0.5,
    source TEXT NOT NULL DEFAULT 'user',
    key TEXT UNIQUE,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    embedding BLOB,
    provenance TEXT NOT NULL DEFAULT 'stated',  -- stated | inferred
    status TEXT NOT NULL DEFAULT 'active',      -- active | proposed | rejected
    evidence TEXT NOT NULL DEFAULT '',
    uses INTEGER NOT NULL DEFAULT 0     -- times recalled into a conversation
);
CREATE INDEX IF NOT EXISTS idx_memories_kind ON memories(kind);
CREATE TABLE IF NOT EXISTS episodes(
    id INTEGER PRIMARY KEY,
    ts REAL NOT NULL,
    session TEXT NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    meta TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_episodes_ts ON episodes(ts);
CREATE TABLE IF NOT EXISTS actions(
    id INTEGER PRIMARY KEY,
    ts REAL NOT NULL,
    device TEXT NOT NULL,
    action TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'user',
    chain TEXT NOT NULL DEFAULT ''           -- hash chain (basil/chainlog.py)
);
CREATE TABLE IF NOT EXISTS reminders(
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL DEFAULT 'reminder', -- reminder | timer
    text TEXT NOT NULL,
    due_at REAL NOT NULL,
    repeat TEXT NOT NULL DEFAULT '',      -- '' | daily | weekdays | weekly
    room TEXT,
    status TEXT NOT NULL DEFAULT 'pending', -- pending | fired | cancelled
    created_at REAL NOT NULL,
    fired_at REAL
);
-- the reminder loop asks for due rows every second; fired ones are kept, so without this it reads them all
CREATE INDEX IF NOT EXISTS idx_reminders_status_due ON reminders(status, due_at);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS health_daily(
    date TEXT PRIMARY KEY,
    sleep_hours REAL, sleep_score REAL, resting_hr REAL, hrv REAL,
    steps INTEGER, body_battery REAL, stress REAL,
    source TEXT, updated_at REAL
);
CREATE TABLE IF NOT EXISTS body_log(
    date TEXT PRIMARY KEY,
    weight_lb REAL NOT NULL, fat_pct REAL, muscle_lb REAL,
    source TEXT, updated_at REAL
);
CREATE TABLE IF NOT EXISTS workouts(
    id INTEGER PRIMARY KEY,
    date TEXT NOT NULL, start TEXT NOT NULL DEFAULT '', kind TEXT NOT NULL,
    duration_min REAL, avg_hr REAL, calories REAL, source TEXT,
    UNIQUE(date, start, kind)
);
CREATE TABLE IF NOT EXISTS logged_workouts(
    id INTEGER PRIMARY KEY,
    date TEXT NOT NULL, start TEXT NOT NULL DEFAULT '', logged_at REAL NOT NULL,
    kind TEXT NOT NULL,                         -- cardio | hold (lifting sets live in lift_sets)
    exercise TEXT NOT NULL DEFAULT '',
    distance_m REAL, duration_s REAL,
    raw TEXT NOT NULL DEFAULT '', source TEXT NOT NULL DEFAULT 'manual'
);
CREATE TABLE IF NOT EXISTS food_log(
    id INTEGER PRIMARY KEY,
    date TEXT NOT NULL, time TEXT NOT NULL DEFAULT '', item TEXT NOT NULL,
    calories REAL, protein_g REAL, carbs_g REAL, fat_g REAL,
    UNIQUE(date, time, item)
);
CREATE TABLE IF NOT EXISTS gym_sessions(
    id INTEGER PRIMARY KEY,
    client TEXT NOT NULL,
    event_id TEXT,
    event_title TEXT,
    scheduled_start REAL,
    scheduled_end REAL,
    started_at REAL NOT NULL,
    ended_at REAL,
    last_motion REAL,
    status TEXT NOT NULL DEFAULT 'active',   -- active | completed
    end_reason TEXT,
    notes TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS tasks(
    id INTEGER PRIMARY KEY,
    title TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT 'working',   -- working | waiting_on_you | blocked | done
    note TEXT NOT NULL DEFAULT '',
    question TEXT NOT NULL DEFAULT '',
    default_answer TEXT NOT NULL DEFAULT '',
    blocked_reason TEXT NOT NULL DEFAULT '',
    next_action TEXT NOT NULL DEFAULT '',
    due TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    done_at REAL
);
CREATE TABLE IF NOT EXISTS open_loops(
    id INTEGER PRIMARY KEY,
    what TEXT NOT NULL,
    who TEXT NOT NULL DEFAULT '',
    direction TEXT NOT NULL DEFAULT 'i_owe',  -- i_owe | owed_to_me
    due TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'open',      -- open | closed | dropped
    hard INTEGER NOT NULL DEFAULT 0,          -- 1 = a fixed date (a filing, a flight), 0 = a goal date
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    closed_at REAL
);
CREATE TABLE IF NOT EXISTS notifications(
    id INTEGER PRIMARY KEY,
    ts REAL NOT NULL,
    kind TEXT NOT NULL,
    text TEXT NOT NULL,
    spoken INTEGER NOT NULL DEFAULT 0,
    held_for_quiet INTEGER NOT NULL DEFAULT 0,
    seen INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS request_stats(               -- basil/measure.py: daily counts, no words
    day TEXT NOT NULL CHECK(day GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
    category TEXT NOT NULL CHECK(category IN ('chat','house','reminders','tasks','mail_calendar','media','phone',
        'pc','health','memory','info','briefing','files','system')),
    outcome TEXT NOT NULL CHECK(outcome IN ('success','failure','unknown')),
    v INTEGER NOT NULL DEFAULT 1 CHECK(v=1),             -- row schema version
    requests INTEGER NOT NULL DEFAULT 0 CHECK(typeof(requests)='integer' AND requests>=0),
    lat_under_1s INTEGER NOT NULL DEFAULT 0 CHECK(typeof(lat_under_1s)='integer' AND lat_under_1s>=0),
    lat_1_to_3s INTEGER NOT NULL DEFAULT 0 CHECK(typeof(lat_1_to_3s)='integer' AND lat_1_to_3s>=0),
    lat_3_to_8s INTEGER NOT NULL DEFAULT 0 CHECK(typeof(lat_3_to_8s)='integer' AND lat_3_to_8s>=0),
    lat_8_to_20s INTEGER NOT NULL DEFAULT 0 CHECK(typeof(lat_8_to_20s)='integer' AND lat_8_to_20s>=0),
    lat_over_20s INTEGER NOT NULL DEFAULT 0 CHECK(typeof(lat_over_20s)='integer' AND lat_over_20s>=0),
    corrected_cancel INTEGER NOT NULL DEFAULT 0 CHECK(typeof(corrected_cancel)='integer' AND corrected_cancel>=0),
    corrected_repeat INTEGER NOT NULL DEFAULT 0 CHECK(typeof(corrected_repeat)='integer' AND corrected_repeat>=0),
    PRIMARY KEY(day, category, outcome)
);
"""

MIGRATIONS = [
    ("actions", "chain", "TEXT NOT NULL DEFAULT ''"),
    ("gate_log", "chain", "TEXT NOT NULL DEFAULT ''"),
    ("memories", "provenance", "TEXT NOT NULL DEFAULT 'stated'"),
    ("memories", "status", "TEXT NOT NULL DEFAULT 'active'"),
    ("memories", "evidence", "TEXT NOT NULL DEFAULT ''"),
    ("memories", "uses", "INTEGER NOT NULL DEFAULT 0"),
    ("open_loops", "hard", "INTEGER NOT NULL DEFAULT 0"),  # 1 = a filing or flight, 0 = a goal date
]


class Database:
    def __init__(self, path: str | Path) -> None:
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.conn = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL" if self.path != ":memory:" else "PRAGMA journal_mode=MEMORY")
        # WAL + NORMAL: no disk flush on every write (it held the event loop ~300 ms). A crash or kill loses nothing;
        # only a power cut can drop the last few writes, and the file never corrupts.
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.execute("PRAGMA secure_delete=ON")  # a deleted row is overwritten, or "forgotten" words stay in the file
        self._migrate()
        self.conn.executescript(SCHEMA)

    def _migrate(self) -> None:
        """Add columns that older databases don't have yet."""
        for table, column, decl in MIGRATIONS:
            cols = [r[1] for r in self.conn.execute(f"PRAGMA table_info({table})").fetchall()]
            if cols and column not in cols:
                self.conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")

    def execute(self, sql: str, params: Iterable[Any] = ()) -> sqlite3.Cursor:
        with self._lock:
            return self.conn.execute(sql, tuple(params))

    def query(self, sql: str, params: Iterable[Any] = ()) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(r) for r in self.conn.execute(sql, tuple(params)).fetchall()]

    def scrub(self) -> None:
        """After a forget: empty the write-ahead log, which still holds the pages as they were. Busy: SQLite does it later."""
        self.execute("PRAGMA wal_checkpoint(TRUNCATE)")

    @contextmanager
    def transaction(self) -> Iterator[None]:
        """Writes that land together or not at all. Other threads wait until it ends, so keep it short and
        never await inside it."""
        with self._lock:
            if self.conn.in_transaction:  # nested: the outer one commits
                yield
                return
            self.conn.execute("BEGIN IMMEDIATE")
            try:
                yield
                self.conn.execute("COMMIT")
            except BaseException:
                self.conn.execute("ROLLBACK")
                raise

    def one(self, sql: str, params: Iterable[Any] = ()) -> dict[str, Any] | None:
        rows = self.query(sql, params)
        return rows[0] if rows else None

    def get_setting(self, key: str, default: str | None = None) -> str | None:
        row = self.one("SELECT value FROM settings WHERE key=?", (key,))
        return row["value"] if row else default

    def set_setting(self, key: str, value: str) -> None:
        self.execute(
            "INSERT INTO settings(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )

    def close(self) -> None:
        with self._lock:
            self.conn.close()
