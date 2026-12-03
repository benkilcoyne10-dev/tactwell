"""CHANGELOG_AUTO.md is read by scripts/next_task.py (the run history) and the HUD (Latest work): every entry
heading has to parse, and the format example in its header has to stay an indented example. On 2026-11-28 an entry
was spliced into that example, which indented the entry (hiding the run) and unindented the example."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from basil.roadmap import parse_runs

LOG = Path(__file__).resolve().parent.parent / "CHANGELOG_AUTO.md"
if not LOG.exists():
    pytest.skip("this copy ships without CHANGELOG_AUTO.md", allow_module_level=True)
EXAMPLE = "    ### YYYY-MM-DD HH:MM · BUILD|RESEARCH|AUDIT · Item name (item-id) · shipped|failed|partial"
FIX = "put the format example back as an indented line and the entry directly above the newest one"


def test_every_entry_heading_parses_and_the_example_stays_an_example() -> None:
    text = LOG.read_text(encoding="utf-8")
    lines = text.splitlines()
    assert EXAMPLE in lines, f"the format example in CHANGELOG_AUTO.md's header was changed: {FIX}"
    headings = [line for line in lines if line.startswith("### ")]
    assert len(parse_runs(text)) == len(headings), f"an entry heading in CHANGELOG_AUTO.md doesn't parse: {FIX}"
    hidden = [line.strip()[:80] for line in lines if re.match(r"^\s+### \d{4}-\d{2}-\d{2}", line)]
    assert hidden == [], f"an indented entry heading is invisible to next_task and the HUD: {hidden[:2]}; {FIX}"
    first_entry = next(i for i, line in enumerate(lines) if line.startswith("### "))
    assert lines.index(EXAMPLE) < first_entry, f"an entry sits above the format example: {FIX}"
