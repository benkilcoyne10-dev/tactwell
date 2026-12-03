"""Basil's evolution log: night by night, before and after, from his own changelog."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from basil.cos.evolution import Evolution, build, entries, evening_of

LOG = """# Automatic changelog

    ### YYYY-MM-DD HH:MM · BUILD|RESEARCH|AUDIT · Item name (item-id) · shipped|failed|partial

### 2026-11-28 01:10 · BUILD · Signature sprint (23-sig) · shipped
Ranks the spots.
- Tests: 1,212 passed
- Try: "Basil, where should I get signatures?"

### 2026-11-27 23:30 · BUILD · Broken thing (23-broken) · failed
Rolled back.
- Tests: 1,300 passed
- Try: "Basil, broken"

### 2026-11-27 21:05 · BUILD · Nightly review (22-nightly-review) · shipped
The review.
- Tests: 1,200 passed
- Try: "Basil, review"

### 2026-11-27 18:00 · BUILD · House status (23-house) · shipped
"Basil, house".
- Tests: 1100 passed (2 warnings)
- Try: "Basil, house."

### 2026-11-26 22:00 · BUILD · Timers (23-timers) · partial
First slice.
- Tests: 1000 passed
- Try: "Hey Basil, set a timer for 5 minutes"
"""


def test_entries_read_counts_and_phrases_oldest_first() -> None:
    rows = entries(LOG)
    assert [r["id"] for r in rows] == ["23-timers", "23-house", "22-nightly-review", "23-broken", "23-sig"]
    assert [r["tests"] for r in rows] == [1000, 1100, 1200, 1300, 1212]  # commas and trailing notes both read
    assert rows[1]["say"] == "Basil, house."


def test_a_night_runs_nine_pm_to_nine_pm() -> None:
    rows = {r["id"]: evening_of(r["at"]) for r in entries(LOG)}
    assert rows["23-house"] == "2026-11-26"  # 6 PM belongs to the night that started the evening before
    assert rows["23-sig"] == rows["22-nightly-review"] == "2026-11-27"


def test_build_gives_before_and_after() -> None:
    nights = build(entries(LOG), nightly={"22-nightly-review"})
    assert [n["night"] for n in nights] == ["2026-11-26", "2026-11-27"]
    first, second = nights
    assert first["before"] == {"tests": 0, "asks": 0, "upgrades": 0}
    assert first["after"] == {"tests": 1100, "asks": 2, "upgrades": 1}  # the partial teaches an ask, ships nothing
    assert second["before"] == first["after"]
    # the failed item and the nightly review add nothing; the suite's last count that night is where it ended
    assert second["after"] == {"tests": 1212, "asks": 3, "upgrades": 2}
    assert second["shipped"] == ["Signature sprint"] and second["new_asks"] == ["Basil, where should I get signatures?"]


def test_spoken_line_says_where_it_started_and_what_last_night_added(tmp_path: Path) -> None:
    path = tmp_path / "CHANGELOG_AUTO.md"
    path.write_text(LOG, encoding="utf-8")
    evo = Evolution(path, nightly_fn=lambda: {"22-nightly-review"})
    line = Evolution.line(evo.nights())
    assert line == ("In 2 nights I've gone from 1,100 tests to 1,212 and to 3 things you can ask me for, with 2 "
                    "upgrades shipped. Fri Nov 27: 1 shipped, and you can now say “where should I get "
                    "signatures?”.")
    view = evo.view(limit=1)
    assert [n["night"] for n in view["nights"]] == ["2026-11-27"] and view["first"] == "2026-11-26"
    assert Evolution(tmp_path / "missing.md").view()["line"] == "There's no record of my changes yet."


async def test_instant_answers_how_have_you_changed(tmp_path: Path) -> None:
    path = tmp_path / "CHANGELOG_AUTO.md"
    path.write_text(LOG, encoding="utf-8")
    evo = Evolution(path)
    for ask in ("how have you changed?", "How have you evolved this week", "evolution log", "show me your evolution"):
        said = await evo.instant(ask, True)
        assert said is not None and said[1] == "evolution_log" and said[0].startswith("In 2 nights")
    assert await evo.instant("how have you been?", True) is None
    assert await evo.instant("what can you do?", True) is None


def test_real_changelog_builds() -> None:
    real = Path(__file__).resolve().parent.parent / "CHANGELOG_AUTO.md"
    if not real.exists():
        pytest.skip("this copy ships without CHANGELOG_AUTO.md")
    nights = Evolution(real).nights()
    assert nights and nights[-1]["after"]["tests"] > 0
    assert all(n["after"]["upgrades"] >= n["before"]["upgrades"] for n in nights)


def test_api_route_serves_the_view(tmp_path: Path) -> None:
    from basil import server

    src = Path(server.__file__).read_text(encoding="utf-8")
    assert 'r.add_get("/api/roadmap/evolution", roadmap_evolution)' in src
    app_src = (Path(server.__file__).parent / "app.py").read_text(encoding="utf-8")
    assert "self.instant.extras.append(self.evolution.instant)" in app_src
    assert "register_evolution_tools(self.registry, self.evolution)" in app_src
    # what the route returns is plain JSON
    path = tmp_path / "CHANGELOG_AUTO.md"
    path.write_text(LOG, encoding="utf-8")
    body = json.loads(json.dumps(Evolution(path).view()))
    assert body["nights"][0]["after"]["upgrades"] == 3 and body["line"].startswith("In 2 nights")
