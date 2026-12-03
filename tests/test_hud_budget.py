"""Today stays fast: the HUD's entry bundle stays under its budget and Today's below-the-fold cards stay split out.

The phone downloads and parses the entry script before Today can paint, so it gets a size budget. The lazy
split is pinned from the source (hud/tests/nearview.test.ts checks it too, from the HUD side).
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

HUD = Path(__file__).resolve().parents[1] / "hud"
ENTRY_BUDGET = 475_000  # bytes, minified: 492 KB before the Nov 28 split, 473 KB after, 463 KB once Us left it; raise only on purpose
# HUD 2.0 (Nov 28): Needs you and the habits dock moved into their own lazy chunk (TodayMore.tsx) as well
LAZY = ("WeekendCard", "MoveInCard", "CandidacyCard", "ChainCard", "KeyDatesHorizon", "NeedsYou", "Dock")


def _entry() -> Path:
    html = (HUD / "dist" / "index.html").read_text(encoding="utf-8")
    m = re.search(r'<script type="module"[^>]*src="/(assets/[^"]+\.js)"', html)
    assert m, "dist/index.html has no module entry script"
    return HUD / "dist" / m.group(1)


@pytest.mark.skipif(not (HUD / "dist" / "index.html").exists(), reason="HUD not built")
def test_entry_bundle_within_budget() -> None:
    size = _entry().stat().st_size
    assert size <= ENTRY_BUDGET, f"entry bundle {size:,} B is over the {ENTRY_BUDGET:,} B budget"


def test_below_the_fold_cards_are_lazy_and_near_view() -> None:
    src = (HUD / "src" / "components" / "Today.tsx").read_text(encoding="utf-8")
    block = src[src.index("<NearView"):src.index("</NearView>")]
    for card in LAZY:
        assert re.search(rf"const {card} = lazy\(", src), card
        assert not re.search(rf"^import {card}\b", src, re.M), card
        assert f"<{card} " in block, card
    # HUD 2.0 (hud/research/today/patterns.md): the day itself is on the first screen; it draws from /api/today,
    # which the first screen loads anyway, so it costs the phone nothing extra
    assert "<Timeline " not in block and "<Timeline feed={data}" in src


def test_first_screen_feeds_persist() -> None:
    near = (HUD / "src" / "nearview.ts").read_text(encoding="utf-8")
    use = (HUD / "src" / "components" / "useData.ts").read_text(encoding="utf-8")
    assert "FIRST_SCREEN_FEEDS" in use
    for path in ("/api/today", "/api/weather", "/api/overnight", "/api/attention"):
        assert f'"{path}"' in near
    assert '"/api/focus"' not in near  # a stale focus block would open the tunnel by mistake
