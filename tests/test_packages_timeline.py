"""Packages on the timeline: expected deliveries show as box markers on their day in Today's Next up.

The placement rules are unit-tested in hud/tests/packages.test.ts; this pins that the feed carries the dates the
HUD needs and that Today wires the markers in."""
from __future__ import annotations

from pathlib import Path

HUD = Path(__file__).resolve().parent.parent / "hud"


def test_arriving_rows_carry_expected_dates() -> None:
    src = (Path(__file__).resolve().parent.parent / "basil" / "cos" / "packages.py").read_text(encoding="utf-8")
    assert '"expected": r["expected"]' in src and '"expected_end": r["expected_end"]' in src


def test_today_timeline_merges_package_markers() -> None:
    today = (HUD / "src" / "components" / "Today.tsx").read_text(encoding="utf-8")
    assert "packageMarkers(feed.arriving ?? [], now, 2)" in today
    assert 'aria-label={`Deliveries ${label.toLowerCase()}`}' in today
    assert '<Icon name="package" size={12} />' in today
    lib = (HUD / "src" / "lib.ts").read_text(encoding="utf-8")
    assert "export function packageMarkers(" in lib
    assert "tests/packages.test.ts" in (HUD / "package.json").read_text(encoding="utf-8")
