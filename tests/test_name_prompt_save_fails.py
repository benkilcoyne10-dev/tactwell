""""What should I call you?" says so when the save fails.

save() had try/finally and no catch: a refused or dropped POST /api/user-name became an unhandled promise
rejection (a console error, the robot's fail) and the window gave no reason. Read from the source, so it runs
without node_modules.
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

PROMPT = Path(__file__).resolve().parents[1] / "hud" / "src" / "components" / "NamePrompt.tsx"


class NamePromptSaveFails(unittest.TestCase):
    def test_save_catches_and_shows_why(self) -> None:
        text = PROMPT.read_text(encoding="utf-8")
        save = re.search(r"async function save\(skip: boolean\) \{(.*?)\n  \}\n", text, re.S)
        self.assertIsNotNone(save)
        self.assertRegex(save.group(1), r"\} catch \(e\) \{\s*(//[^\n]*\n\s*)?setWhy\(")
        self.assertTrue('{why && <p role="alert"' in text, "the window shows no reason")


if __name__ == "__main__":
    unittest.main()
