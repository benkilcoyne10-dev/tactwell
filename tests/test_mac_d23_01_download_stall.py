"""install.sh when the network goes away halfway through the download: a stalled connection must end with a
plain message instead of hanging, and a dropped one must say so. Pretend Mac on Linux; not a real Mac."""
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mac_pretend as mp  # noqa: E402


@mp.linux_only
class DownloadStall(unittest.TestCase):
    def test_a_stalled_download_ends_with_a_message(self):
        with tempfile.TemporaryDirectory() as t:
            mac = mp.PretendMac(Path(t))
            start = time.monotonic()
            done = mac.install(timeout=20, FAKE_NET="stall")
            self.assertIsNotNone(done, "the install hung on a stalled download (stopped by the test after 20 s)")
            self.assertLess(time.monotonic() - start, 20)
            self.assertEqual(done.returncode, 1)
            self.assertIn("could not reach github.com, or the download stalled", mp.text(done))
            self.assertFalse((mac.root / "python").exists() or (mac.root / ".new").exists())

    def test_a_dropped_download_says_the_connection_dropped(self):
        for code in ("18", "56", "92"):
            with tempfile.TemporaryDirectory() as t:
                mac = mp.PretendMac(Path(t))
                done = mac.install(FAKE_NET="drop", FAKE_DROP_CODE=code)
                self.assertEqual(done.returncode, 1, code)
                self.assertIn("the internet connection dropped during the download", mp.text(done), code)
                self.assertFalse((mac.root / ".new").exists() or (mac.root / "python").exists(), code)


if __name__ == "__main__":
    unittest.main()
