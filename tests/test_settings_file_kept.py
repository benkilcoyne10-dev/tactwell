"""Saving the API key or the PIN keeps the settings file where it is and as private as it was (security review, SR36)."""
from __future__ import annotations

import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path

from basil import atomic, keybox

KEY = "not-a-real-key-0123456789"


class SettingsFile(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name)
        self.real = self.root / "settings.env"
        self.real.write_text("BASIL_PORT=8765\n", encoding="utf-8")
        (self.root / "app").mkdir()
        self.link = self.root / "app" / ".env"
        self.before = os.environ.get(keybox.NAME)
        os.environ.pop(keybox.NAME, None)

    def tearDown(self) -> None:
        if self.before is None:
            os.environ.pop(keybox.NAME, None)
        else:
            os.environ[keybox.NAME] = self.before
        self.dir.cleanup()

    def linked(self) -> None:
        try:
            os.symlink(self.real, self.link)
        except (OSError, NotImplementedError):
            self.skipTest("this account can't make links here")

    def test_the_key_goes_into_the_file_the_link_names(self) -> None:
        self.linked()
        keybox.save(str(self.link), KEY)
        self.assertTrue(self.link.is_symlink())
        self.assertIn(f"{keybox.NAME}={KEY}", self.real.read_text(encoding="utf-8"))

    def test_the_pin_goes_into_the_file_the_link_names(self) -> None:
        self.linked()
        atomic.write_text(self.link, "BASIL_PORT=8765\nBASIL_PIN_HASH=not-a-real-key\n")
        self.assertTrue(self.link.is_symlink())
        self.assertIn("BASIL_PIN_HASH", self.real.read_text(encoding="utf-8"))

    @unittest.skipIf(sys.platform == "win32", "Windows keeps who may read a file in its own lists")
    def test_a_private_file_stays_private(self) -> None:
        os.chmod(self.real, 0o600)
        keybox.save(str(self.real), KEY)
        self.assertEqual(stat.S_IMODE(self.real.stat().st_mode), 0o600)
        atomic.write_text(self.real, "BASIL_PIN_HASH=not-a-real-key\n")
        self.assertEqual(stat.S_IMODE(self.real.stat().st_mode), 0o600)


if __name__ == "__main__":
    unittest.main()
