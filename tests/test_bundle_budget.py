"""Bundle budget: the HUD's built JavaScript stays under a set size (scripts/bundle_budget.py)."""
from __future__ import annotations

import importlib.util
import os
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("bundle_budget", ROOT / "scripts" / "bundle_budget.py")
bb = importlib.util.module_from_spec(_spec)  # type: ignore[arg-type]
_spec.loader.exec_module(bb)  # type: ignore[union-attr]


LOADS_PAGE = b'import("./Page-def.js");'


def _fake_dist(tmp: Path, entry_bytes: bytes, chunk_bytes: bytes = b"x") -> Path:
    (tmp / "assets").mkdir(parents=True)
    (tmp / "index.html").write_text('<script type="module" crossorigin src="/assets/index-abc.js"></script>', encoding="utf-8")
    (tmp / "assets" / "index-abc.js").write_bytes(LOADS_PAGE + entry_bytes)
    (tmp / "assets" / "Page-def.js").write_bytes(chunk_bytes)
    return tmp


def test_measure_finds_the_entry_from_index_html(tmp_path) -> None:  # type: ignore[no-untyped-def]
    m = bb.measure(_fake_dist(tmp_path, b"a" * 1000))
    entry_raw = len(LOADS_PAGE) + 1000
    assert m["entry"] == "index-abc.js" and m["entry_raw"] == entry_raw and 0 < m["entry_gzip"] < entry_raw
    assert [c["name"] for c in m["chunks"]] == ["Page-def.js"] and m["total_raw"] == entry_raw + 1
    assert bb.over_budget(m) == []


def test_the_previous_builds_leftovers_dont_count(tmp_path) -> None:  # type: ignore[no-untyped-def]
    dist = _fake_dist(tmp_path, b"a" * 1000)
    (dist / "assets" / "index-old.js").write_bytes(b"o" * 900_000)  # last build's entry, kept for open phones
    (dist / "assets" / "Page-old.js").write_bytes(b"p" * 50_000)
    m = bb.measure(dist)
    assert [c["name"] for c in m["chunks"]] == ["Page-def.js"] and m["total_raw"] < 2_000


def test_over_budget_names_each_problem(tmp_path) -> None:  # type: ignore[no-untyped-def]
    big = os.urandom(60_000)  # random bytes don't compress
    m = bb.measure(_fake_dist(tmp_path, big, os.urandom(5_000)))
    tight = {"entry_gzip": 10_000, "entry_raw": 50_000, "chunk_gzip": 1_000, "total_raw": 60_000}
    problems = bb.over_budget(m, tight)
    assert len(problems) == 4
    assert problems[0].startswith("entry index-abc.js is") and "gzipped" in problems[0]
    assert any(p.startswith("chunk Page-def.js") for p in problems)


def test_missing_entry_script_is_an_error(tmp_path) -> None:  # type: ignore[no-untyped-def]
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    with pytest.raises(ValueError):
        bb.measure(tmp_path)


def test_whole_build_counts_css_and_html_but_not_old_builds(tmp_path) -> None:  # type: ignore[no-untyped-def]
    dist = tmp_path
    (dist / "assets").mkdir()
    (dist / "index.html").write_text('<script type="module" src="/assets/index-a.js"></script>'
                                     '<link rel="stylesheet" href="/assets/index-a.css">', encoding="utf-8")
    (dist / "assets" / "index-a.js").write_bytes(b'import("./Page-b.js");' + b"a" * 100)
    (dist / "assets" / "Page-b.js").write_bytes(b'const css="assets/Page-b.css";')
    (dist / "assets" / "index-a.css").write_bytes(b"c" * 2_000)
    (dist / "assets" / "Page-b.css").write_bytes(b"d" * 300)
    (dist / "assets" / "index-old.css").write_bytes(b"o" * 90_000)  # last build's stylesheet, kept for open phones
    m = bb.measure(dist)
    html = len((dist / "index.html").read_bytes())
    assert sorted(c["name"] for c in m["css"]) == ["Page-b.css", "index-a.css"] and m["css_raw"] == 2_300
    assert m["build_raw"] == m["total_raw"] + 2_300 + html and m["files"] == 5
    assert bb.over_budget(m) == []
    tight = {**bb.BUDGET, "build_raw": 1_000}
    assert bb.over_budget(m, tight) == [f"the whole build (JS + CSS + HTML) is {m['build_raw'] / 1000:.0f} KB raw "
                                        "(budget 1 KB)"]


def test_budget_runs_at_the_end_of_every_build() -> None:
    import json
    build = json.loads((ROOT / "hud" / "package.json").read_text(encoding="utf-8"))["scripts"]["build"]
    assert build.rstrip().endswith("node scripts/budget.mjs")
    assert bb.BUDGET["build_raw"] <= bb.TARGET_BUILD == 2_000_000  # raised only on the user's yes
    assert bb.BUDGET["total_raw"] == bb.BUDGET["build_raw"] == 2_000_000 and bb.BUDGET["entry_gzip"] == 150_000  # raised only on the user's yes


@pytest.mark.skipif(not (bb.DIST / "index.html").exists(), reason="HUD not built")
def test_the_real_hud_fits_its_budget() -> None:
    problems = bb.over_budget(bb.measure())
    assert problems == [], "; ".join(problems)
