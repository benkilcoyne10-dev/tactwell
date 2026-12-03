"""Tamper-evident logs: the gate log and the house action log are hash-chained.

Each row's ``chain`` is the SHA-256 of the row before it plus its own columns, so a row that was edited, removed or
slipped in no longer adds up. The settings table keeps where the chain starts, the hash it hangs from (after old rows
are pruned) and the newest row, so rows cut off either end show too. Garlic checks both every night.

shortcut: the hashes and their bookkeeping live in the same database, so someone who rewrites all of it can forge a
clean chain; copy the newest hash off this PC if that matters. Rows written before the chain began aren't covered.
"""
from __future__ import annotations

import hashlib
import json
from contextlib import contextmanager
from typing import Any, Iterator

TABLES = {
    "gate_log": ("id", "ts", "event", "action_id", "kind", "description", "session", "source", "reason"),
    "actions": ("id", "ts", "device", "action", "source"),
}


def _key(table: str) -> str:
    return f"chain.{table}"


def _state(db: Any, table: str) -> dict[str, Any]:
    return json.loads(db.get_setting(_key(table), "") or "{}")


def _digest(table: str, prev: str, row: dict[str, Any]) -> str:
    body = json.dumps([row[c] for c in TABLES[table]])
    return hashlib.sha256(f"{prev}\n{body}".encode()).hexdigest()


@contextmanager
def _atomic(db: Any) -> Iterator[None]:
    with db._lock:
        db.execute("SAVEPOINT chain")
        try:
            yield
        except BaseException:
            db.execute("ROLLBACK TO chain")
            db.execute("RELEASE chain")
            raise
        db.execute("RELEASE chain")


def append(db: Any, table: str, values: dict[str, Any]) -> None:
    """Insert one row and link it to the one before. The insert comes first: it takes SQLite's write lock, so a
    second process can't link to the same row."""
    with _atomic(db):
        marks = ",".join("?" * len(values))
        rid = db.execute(f"INSERT INTO {table}({','.join(values)}) VALUES({marks})", values.values()).lastrowid
        try:
            state = _state(db, table)
            if not state and db.one(f"SELECT 1 FROM {table} WHERE chain != '' LIMIT 1"):
                state = {"start": 0}  # the bookkeeping vanished: starting over would hide that
            prev = state["head"][1] if "head" in state else ""
        except (ValueError, LookupError, TypeError):
            state, prev = {"start": 0}, ""  # damaged bookkeeping: keep logging, and verify() still reports it
        row = db.one(f"SELECT * FROM {table} WHERE id=?", (rid,))
        link = _digest(table, prev, row)
        db.execute(f"UPDATE {table} SET chain=? WHERE id=?", (link, rid))
        state.setdefault("start", rid)
        state["head"] = [rid, link]
        db.set_setting(_key(table), json.dumps(state))


def prune(db: Any, table: str, cutoff: float) -> None:
    """Drop the oldest rows (all before the first one at or after ``cutoff``) and remember the hash they ended on."""
    with _atomic(db):
        first = db.one(f"SELECT MIN(id) AS id FROM {table} WHERE ts >= ?", (cutoff,))["id"]
        if first is None:
            return
        last = db.one(f"SELECT id, chain FROM {table} WHERE id < ? ORDER BY id DESC LIMIT 1", (first,))
        if last is None:
            return
        db.execute(f"DELETE FROM {table} WHERE id < ?", (first,))
        state = _state(db, table)
        if "start" in state and last["id"] >= state["start"]:
            state.update(start=first, anchor=last["chain"])
            db.set_setting(_key(table), json.dumps(state))


def reset(db: Any, table: str) -> None:
    """Start over after the user deleted a whole log himself (Memory → What I keep)."""
    db.set_setting(_key(table), "")


def verify(db: Any, table: str) -> str:
    """What's wrong with the chain, in a few words; empty when it holds (or nothing has been chained yet)."""
    with db._lock:
        try:
            state = _state(db, table)
            if db.one("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)) is None:
                return "the log's table is gone" if state else ""
            if not state:
                chained = db.one(f"SELECT id FROM {table} WHERE chain != '' LIMIT 1")
                return "the chain's bookkeeping is missing" if chained else ""
            prev, last = str(state.get("anchor", "")), None
            for row in db.query(f"SELECT * FROM {table} WHERE id >= ? ORDER BY id", (state["start"],)):
                if row["chain"] != _digest(table, prev, row):
                    return f"row {row['id']} doesn't follow the one before it (changed, removed or added)"
                prev, last = row["chain"], row["id"]
            if [last, prev] != state["head"]:
                return "the newest rows are missing"
        except (ValueError, LookupError, TypeError):
            return "the chain's bookkeeping is damaged"
    return ""
