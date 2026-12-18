"""The pack picker lists only what this build has.

0.2.0's picker promised separate sign-ins for others at home, the phone working without a connection, a business
desk and search across the PC, but none of those features is in this build: picking the pack switched on nothing."""
from __future__ import annotations

import importlib.util
import unittest

from basil import packs

# words of a picker line -> the module that would have to be in the build for it to be true
NEEDS = {"Separate sign-ins": "basil.household", "without a connection": "basil.offline_phone",
         "business desk": "basil.bizdesk", "Search everything": "basil.search", "House rules": "basil.automations"}


class Settings:
    def __init__(self) -> None:
        self.rows: dict[str, str] = {}

    def get_setting(self, key: str, default: str | None = None) -> str | None:
        return self.rows.get(key, default)

    def set_setting(self, key: str, value: str) -> None:
        self.rows[key] = value


class PicksPromiseOnlyWhatIsBuilt(unittest.TestCase):
    def test_every_line_on_the_picker_is_a_feature_in_this_build(self) -> None:
        shown = [line for p in packs.status(Settings(), env={})["packs"] for line in p["includes"]]
        self.assertTrue(shown)
        for line in shown:
            for words, module in NEEDS.items():
                if words.lower() in line.lower():
                    self.assertIsNotNone(importlib.util.find_spec(module), f"{line!r} needs {module}")

    def test_the_features_that_are_here_are_still_offered(self) -> None:
        shown = " ".join(line for p in packs.status(Settings(), env={})["packs"] for line in p["includes"])
        for words in ("House rules", "Documents in", "logged workout"):
            self.assertIn(words, shown)


if __name__ == "__main__":
    unittest.main()
