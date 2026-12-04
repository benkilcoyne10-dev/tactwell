"""A real .fit file through fitparse: preview first, then saved. The file is built here from made-up numbers.
Skipped where fitparse isn't installed."""
from __future__ import annotations

import struct
from pathlib import Path

import pytest

from basil.db import Database
from basil.integrations.health import HealthStore

pytest.importorskip("fitparse")


def _crc(data: bytes) -> int:
    table = (0x0000, 0xCC01, 0xD801, 0x1400, 0xF001, 0x3C00, 0x2800, 0xE401,
             0xA001, 0x6C00, 0x7800, 0xB401, 0x5000, 0x9C01, 0x8801, 0x4400)
    crc = 0
    for byte in data:
        for nibble in (byte & 0xF, byte >> 4):
            tmp = table[crc & 0xF]
            crc = ((crc >> 4) & 0x0FFF) ^ tmp ^ table[nibble]
    return crc


def _fit() -> bytes:
    """One session message: start_time, sport=running, 30 minutes, average HR 150, 300 kcal."""
    fields = ((2, 4, 0x86), (5, 1, 0x00), (7, 4, 0x86), (16, 1, 0x02), (11, 2, 0x84))
    definition = struct.pack("<BBBHB", 0x40, 0, 0, 18, len(fields)) + b"".join(bytes(f) for f in fields)
    data = struct.pack("<BIBIBH", 0x00, 1_100_000_000, 1, 1_800_000, 150, 300)
    body = definition + data
    head = struct.pack("<BBHI4s", 12, 16, 2132, len(body), b".FIT")
    return head + body + struct.pack("<H", _crc(head + body))


def test_a_fit_file_previews_then_saves(tmp_path: Path) -> None:
    path = tmp_path / "tmp123.fit"
    path.write_bytes(_fit())
    store = HealthStore(Database(tmp_path / "h.db"))
    found = store.read_file_for_preview(str(path), "run.fit")
    path.unlink()  # the preview closed the file
    assert len(found["workouts"]) == 1 and store.db.one("SELECT COUNT(*) AS n FROM workouts")["n"] == 0
    store.import_export(found)
    row = store.db.one("SELECT * FROM workouts")
    assert (row["kind"], row["duration_min"], row["avg_hr"], row["calories"], row["source"]) == (
        "Running", 30.0, 150, 300, "fit:run.fit")
