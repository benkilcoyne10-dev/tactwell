"""Keyboard-first: "g" + letter goes to any page, "?" opens the cheat sheet, never while typing.

Chord timing and the key map are unit-tested in hud/tests/keys.test.ts; this pins the wiring and that every go-to
target is a real tab or section alias the HUD knows."""
from __future__ import annotations

import re
from pathlib import Path

HUD = Path(__file__).resolve().parent.parent / "hud"


def _go_targets() -> list[str]:
    lib = (HUD / "src" / "lib.ts").read_text(encoding="utf-8")
    block = lib.split("export const GO_KEYS", 1)[1].split("};", 1)[0]
    return re.findall(r'\w: \["([^"]+)", "[^"]+"\]', block)


def test_every_go_target_is_a_tab_or_alias() -> None:
    app = (HUD / "src" / "App.tsx").read_text(encoding="utf-8")
    targets = _go_targets()
    assert len(targets) >= 15
    for t in targets:
        assert f'key: "{t}"' in app or re.search(rf'^\s+"?{re.escape(t)}"?: \["', app, re.M), t


def test_app_wires_chords_and_cheat_sheet_and_skips_fields() -> None:
    app = (HUD / "src" / "App.tsx").read_text(encoding="utf-8")
    assert "goChord(pendingAt, e.key, Date.now())" in app
    assert 'e.key === "?"' in app and "<KeyboardHelp open={keysOpen}" in app
    assert "/^(INPUT|TEXTAREA|SELECT)$/.test(el?.tagName" in app  # never while typing
    help_ = (HUD / "src" / "components" / "KeyboardHelp.tsx").read_text(encoding="utf-8")
    assert "GO_KEYS" in help_ and "never fire while you're typing" in help_
    assert "tests/keys.test.ts" in (HUD / "package.json").read_text(encoding="utf-8")
