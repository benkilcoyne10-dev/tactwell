"""The brain dump opens on the first ask (read from the source: the HUD can't be built here).

Its code now loads only when someone first asks for it, so the sheet mounts after that ask's event has already
gone by. So it starts open: waiting for the next event would make the first tap on "Brain dump" do nothing."""
from __future__ import annotations

import re
import unittest
from pathlib import Path

HUD = Path(__file__).resolve().parent.parent / "hud" / "src"


class BrainDumpFirstAsk(unittest.TestCase):
    def test_a_sheet_mounted_by_the_ask_starts_open(self) -> None:
        app = (HUD / "App.tsx").read_text(encoding="utf-8")
        sheet = (HUD / "components" / "BrainDump.tsx").read_text(encoding="utf-8")
        mounted = re.search(r"\{\s*(\w+)\s*&&\s*<Suspense[^>]*>\s*<BrainDump\b([^>]*)/>", app)
        if mounted is None:  # mounted from the start: it hears the first ask itself
            self.assertRegex(app, r"<BrainDump\b")
            return
        start = re.search(r"const \[open, setOpen\] = useState\(([^)]*)\)", sheet)
        self.assertIsNotNone(start)
        self.assertNotEqual(start.group(1).strip(), "false",
                            "App mounts the sheet only after the first ask, and the sheet starts closed")
        prop = start.group(1).strip()
        self.assertRegex(sheet, rf"function BrainDump\(\{{[^}}]*\b{re.escape(prop)}\b")
        self.assertRegex(mounted.group(2), rf"\b{re.escape(prop)}\b")


if __name__ == "__main__":
    unittest.main()
