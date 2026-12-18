"""Opening the command palette on a new install makes no failed request.

The palette asked for /api/capabilities every time it opened. A new install has no such route (basil/generic.py
hides the first owner's capability map), so each open logged a 404 in the browser console. It now asks only where
the owner's features are on. Read from the source, so it runs without node_modules.
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PALETTE = ROOT / "hud" / "src" / "components" / "CommandPalette.tsx"
GENERIC = ROOT / "basil" / "generic.py"


class PaletteOnANewInstall(unittest.TestCase):
    def test_the_route_is_hidden_on_a_new_install(self) -> None:
        self.assertTrue('"/api/capabilities"' in GENERIC.read_text(encoding="utf-8"))

    def test_the_palette_asks_for_it_only_for_the_owner(self) -> None:
        text = PALETTE.read_text(encoding="utf-8")
        calls = [m.start() for m in re.finditer(r'api<[^>]*>\("/api/capabilities"\)', text)]
        self.assertEqual(len(calls), 1)
        line = text[text.rfind("\n", 0, calls[0]) + 1:text.find("\n", calls[0])]
        self.assertRegex(line, r"^\s*if \(owner\) void api")
        self.assertTrue("}, [open, owner]);" in text, "the palette's effect doesn't follow the owner flag")


if __name__ == "__main__":
    unittest.main()
