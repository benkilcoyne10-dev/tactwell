"""Picker check on the new moments (moments2.jsonl): which turns choose() offers a remark for, given what was said,
what the tools returned and the day's fact. A remark offered on a moment that doesn't welcome one is a miss."""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from basil.brain import wit

rows = [json.loads(line) for line in (Path(__file__).parent / "moments2.jsonl").read_text(encoding="utf-8").splitlines()]
for level in ("light", "full"):
    offered = {r["id"]: wit.choose(r["said"], r["data"], [wit.Fact(f["kind"], f["text"]) for f in r["facts"]], level)
               for r in rows}
    misses = [i for i, c in offered.items() if c.allowed and not next(r for r in rows if r["id"] == i)["welcome"]]
    welcome = [i for i, c in offered.items() if c.allowed and next(r for r in rows if r["id"] == i)["welcome"]]
    print(f"{level}: offered on {len(welcome)} of 20 welcome moments; misses on {len(misses)} of 22 others {misses}")
