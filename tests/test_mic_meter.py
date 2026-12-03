"""Mic level in the chat bar: live bars while the mic is open, so the user can see Basil hears him.

The level curve and the meter window are unit-tested in hud/tests/mic.test.ts; this pins the wiring."""
from __future__ import annotations

from pathlib import Path

HUD = Path(__file__).resolve().parent.parent / "hud"


def test_chat_bar_shows_meter_while_listening() -> None:
    console = (HUD / "src" / "components" / "Console.tsx").read_text(encoding="utf-8")
    assert "{(recording || (handsFree && orb === \"listening\")) && <MicMeter level={level} warnQuiet={recording} />}" in console
    meter = (HUD / "src" / "components" / "MicMeter.tsx").read_text(encoding="utf-8")
    assert "requestAnimationFrame" in meter and "cancelAnimationFrame" in meter  # no React render per frame, cleaned up
    assert "prefers-reduced-motion" in meter
    assert "can't hear you" in meter and 'role="status"' in meter
    assert "tests/mic.test.ts" in (HUD / "package.json").read_text(encoding="utf-8")
