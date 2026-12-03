"""'Basil, what did you build last night?': the morning debrief, said from the changelog with no model call."""
from __future__ import annotations

from datetime import datetime

from basil.roadmap import Roadmap, is_debrief_request

LOG = """# Automatic changelog

### 2026-11-27 05:40 · BUILD · Small polish (2-small-polish) · shipped
A tweak.

### 2026-11-27 03:00 · BUILD · Presence that works (11-presence) · partial
Not started: needs Home Assistant Green.
- Snapshot: none

### 2026-11-26 21:30 · BUILD · Basil's character, sharpened (16-basil-s-character-sharpened) · shipped
His character, written down.

### 2026-11-26 21:10 · BUILD · "What did I miss?" (2-what-did-i-miss) · shipped
A digest of what came in while you were away.
"""
BACKLOG = """# Basil roadmap

## 16. Us

- [x] [BUILD] **Basil's character, sharpened**: his character. {M, NOW} ★★★★

## 2. Today

- [x] [BUILD] **"What did I miss?"**: a digest. {S, NOW} ★★★
- [x] [BUILD] **Small polish**: a tweak. {S, DEC}
"""


def _roadmap(tmp_path, db) -> Roadmap:  # type: ignore[no-untyped-def]
    (tmp_path / "BACKLOG.md").write_text(BACKLOG, encoding="utf-8")
    (tmp_path / "CHANGELOG_AUTO.md").write_text(LOG, encoding="utf-8")
    rm = Roadmap(tmp_path / "BACKLOG.md", db)
    rm.star("16-basil-s-character-sharpened", True)
    rm.star("2-what-did-i-miss", True)
    return rm


def test_the_ways_owner_asks() -> None:
    for asked in ("Basil, what did you build last night?", "what did you do overnight", "Debrief me.",
                  "hey basil what's new", "What happened last night?", "give me the debrief",
                  "what did you work on while I was asleep"):
        assert is_debrief_request(asked), asked
    for other in ("what did I miss?", "what's new with the Frontier install", "build me a playlist",
                  "debrief the board minutes", "Basil, status"):
        assert not is_debrief_request(other), other


def test_said_in_his_voice_stars_first(tmp_path, db) -> None:  # type: ignore[no-untyped-def]
    rm = _roadmap(tmp_path, db)
    said = rm.debrief_line(datetime(2026, 11, 27, 7, 30), name="Sam")
    # his ★★★★ pick, then the ★★★ one, then the rest; the comma in a name would read as a list break
    assert said == ("Good morning, Sam. While you slept I shipped 3 upgrades. The ones you asked for first: "
                    "Basil's character sharpened, What did I miss? and Small polish. 1 thing is waiting on you. "
                    "The rest is in the roadmap.")
    rm.dismiss_overnight("2026-11-27 05:40")
    assert rm.debrief_line(datetime(2026, 11, 27, 7, 30), name="Sam") == said  # tapping "Got it" on the card doesn't hide it
    assert rm.debrief_line(datetime(2026, 11, 27, 15, 0), name="Sam").startswith("Sam. While you slept")


def test_nothing_shipped_says_nothing(tmp_path, db) -> None:  # type: ignore[no-untyped-def]
    (tmp_path / "BACKLOG.md").write_text("# Basil roadmap\n", encoding="utf-8")
    (tmp_path / "CHANGELOG_AUTO.md").write_text("# Automatic changelog\n", encoding="utf-8")
    assert Roadmap(tmp_path / "BACKLOG.md", db).debrief_line(datetime(2026, 11, 27, 7, 30)) == ""
