"""With SYSTEM_VERSION_COMPAT=1 in the shell, macOS 11 and later answer 10.16 to old programs, sw_vers included.
install.sh then refused a new Mac as too old. Pretend Mac on Linux: the stand-in sw_vers copies that behaviour."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mac_pretend as mp  # noqa: E402


@mp.linux_only
class VersionCompat(unittest.TestCase):
    def test_the_real_version_is_read(self):
        with tempfile.TemporaryDirectory() as t:
            mac = mp.PretendMac(Path(t))
            try:
                done = mac.install(SYSTEM_VERSION_COMPAT="1", FAKE_MACOS="15.5", TACTWELL_NO_OPEN="1")
            finally:
                mac.stop()
            self.assertEqual(done.returncode, 0, mp.text(done))
            self.assertIn("for macOS 15.5", mp.text(done))

    def test_an_old_mac_is_still_refused(self):
        with tempfile.TemporaryDirectory() as t:
            mac = mp.PretendMac(Path(t))
            done = mac.install(SYSTEM_VERSION_COMPAT="1", FAKE_MACOS="12.7")
            self.assertEqual(done.returncode, 1)
            self.assertIn("has macOS 12.7, and Tactwell needs macOS 13.0", mp.text(done))


if __name__ == "__main__":
    unittest.main()
