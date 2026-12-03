"""Quick capture tile: a home-screen shortcut that opens straight into the brain dump."""
from __future__ import annotations

import json
from pathlib import Path

HUD = Path(__file__).resolve().parent.parent / "hud"


def test_manifest_has_a_capture_shortcut_android_will_show():
    manifest = json.loads((HUD / "public" / "manifest.webmanifest").read_text(encoding="utf-8"))
    shortcuts = manifest["shortcuts"]
    capture = next(s for s in shortcuts if s["url"] == "/?capture")
    assert capture["short_name"] == "Capture" and capture["icons"]
    # Android's launcher shows the first four long-press shortcuts: capture has to be among them
    assert shortcuts.index(capture) < 4


def test_the_hud_opens_the_brain_dump_from_the_tile():
    app = (HUD / "src" / "App.tsx").read_text(encoding="utf-8")
    assert "wantsCapture(location.search)" in app and "openBrainDump" in app
    assert '"capture"].filter' in app  # the ?capture is stripped once used, so a reload doesn't reopen it
    assert "wantsCapture(target.search)" in app  # also when Basil is already open
