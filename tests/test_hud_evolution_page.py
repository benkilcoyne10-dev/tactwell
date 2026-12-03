"""Basil's evolution log, the page: Basil -> Roadmap's night card shows how Basil changed night by night
(tests, things to ask for: before -> after), the headline line, and each night's new phrases, read from
GET /api/roadmap/evolution. The old "Latest work" card is folded into the newest night, which starts open,
so the same entries aren't drawn twice."""
from __future__ import annotations

from pathlib import Path

SRC = (Path(__file__).resolve().parent.parent / "hud" / "src" / "components" / "Roadmap.tsx").read_text(
    encoding="utf-8")
NIGHTS = SRC[SRC.index("function Nights("):SRC.index("function Row(")]


def test_nights_read_the_evolution_api() -> None:
    assert 'useData<Evo>("/api/roadmap/evolution", version, 30 * 60000)' in NIGHTS
    assert 'title={`How ${NAME} changed`}' in NIGHTS  # a HUD 2.0 tile header since Nov 29
    assert "{evo?.line && <p" in NIGHTS  # the one-line "in N nights I've gone from ..." headline


def test_each_night_shows_before_and_after() -> None:
    assert "x.night === n.night" in NIGHTS  # matched by night, not by position
    assert "tests {num(e.before.tests)} → " in NIGHTS and "{num(e.after.tests)}" in NIGHTS
    assert "asks {e.before.asks} → " in NIGHTS and "{e.after.asks}" in NIGHTS
    assert "New to say: {e.new_asks.slice(0, 3)" in NIGHTS


def test_page_still_works_without_evolution_data() -> None:
    """The evolution read failing (older Basil, cache miss) leaves the night card as it was."""
    assert "{e && (" in NIGHTS and "e?.new_asks.length" in NIGHTS


def test_latest_work_folds_into_the_newest_night() -> None:
    assert "function LatestWork" not in SRC and "<LatestWork" not in SRC
    assert "picked === undefined ? nights[0]?.night ?? null : picked" in NIGHTS  # newest night opens by default
    assert "RESULT[i.result as Run[\"result\"]]" in NIGHTS and "runTime(i.at)" in NIGHTS  # result mark and time kept


def test_evolution_api_is_served() -> None:
    server = (Path(__file__).resolve().parent.parent / "basil" / "server.py").read_text(encoding="utf-8")
    assert '"/api/roadmap/evolution"' in server
