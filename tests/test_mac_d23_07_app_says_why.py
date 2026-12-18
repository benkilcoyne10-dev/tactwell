"""Tactwell.app has no window (LSUIElement), so when it could not start Tactwell nothing at all was shown. Now it
shows an alert with the reason through osascript. Pretend Mac on Linux: osascript is a stand-in that records."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mac_pretend as mp  # noqa: E402


@mp.linux_only
class AppSaysWhy(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.mac = mp.PretendMac(Path(self.tmp.name))
        (self.mac.bin / "osascript").write_text('#!/bin/bash\nfor a in "$@"; do echo "osascript: $a"; done >> "$FAKE_CALLS"\n',
                                                encoding="utf-8", newline="\n")
        (self.mac.bin / "osascript").chmod(0o755)
        self.assertEqual(self.mac.install(TACTWELL_NO_OPEN="1").returncode, 0)
        self.mac.tool("stop")

    def tearDown(self):
        self.mac.stop()
        self.tmp.cleanup()

    def open_app(self, **extra):
        return subprocess.run([str(self.mac.app / "Contents" / "MacOS" / "Tactwell")], capture_output=True,
                              env=self.mac.env(TACTWELL_NO_OPEN="1", **extra), timeout=120)

    def test_a_failed_start_shows_an_alert_with_the_reason(self):
        done = self.open_app(FAKE_LSOF_CMD="zoom.us")
        self.assertEqual(done.returncode, 1)
        said = self.mac.called()
        self.assertIn("osascript: Tactwell did not start", said)
        self.assertIn("port " + str(self.mac.port) + " is used by another program (zoom.us)", said)

    def test_a_good_start_shows_no_alert_and_says_where(self):
        done = self.open_app()
        self.assertEqual(done.returncode, 0, mp.text(done))
        self.assertEqual(mp.text(done).strip(), f"Tactwell is running at http://127.0.0.1:{self.mac.port}")
        self.assertNotIn("osascript", self.mac.called())


if __name__ == "__main__":
    unittest.main()
