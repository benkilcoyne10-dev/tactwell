"""The start and stop command told its own server from another program by matching the full folder path in ps's
output. If ps writes letters such as an accent in escaped form (as BSD ps does outside a UTF-8 locale; assumed,
not checked on a Mac), a running Tactwell looked stopped and stop left it running. Pretend Mac on Linux."""
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mac_pretend as mp  # noqa: E402

ESCAPING_PS = {"LANG": "C", "FAKE_PS_VIS": "1"}  # no UTF-8 locale, as when the app is opened from Finder


@mp.linux_only
class PidCheckAscii(unittest.TestCase):
    def test_status_and_stop_with_an_accent_in_the_home_folder(self):
        with tempfile.TemporaryDirectory() as t:
            mac = mp.PretendMac(Path(t))
            self.assertIn("ë", str(mac.root))
            try:
                self.assertEqual(mac.install(TACTWELL_NO_OPEN="1").returncode, 0)
                done = mac.tool("status", **ESCAPING_PS)
                self.assertEqual(done.returncode, 0, mp.text(done))
                done = mac.tool("stop", **ESCAPING_PS)
                self.assertIn("Tactwell stopped.", mp.text(done))
                for _ in range(20):
                    if not mac.answers():
                        break
                    time.sleep(0.2)
                self.assertFalse(mac.answers(), "stop left the server running")
            finally:
                mac.stop()

    def test_a_reused_pid_of_another_program_is_still_left_alone(self):
        import subprocess
        with tempfile.TemporaryDirectory() as t:
            mac = mp.PretendMac(Path(t))
            self.assertEqual(mac.install(TACTWELL_NO_OPEN="1").returncode, 0)
            mac.tool("stop")
            other = subprocess.Popen(["sleep", "30"])
            try:
                (mac.root / "tactwell.pid").write_text(f"{other.pid}\n", encoding="utf-8")
                done = mac.tool("stop", **ESCAPING_PS)
                self.assertIn("Tactwell was not running.", mp.text(done))
                self.assertIsNone(other.poll(), "stop ended another program")
            finally:
                other.kill()
                other.wait()


if __name__ == "__main__":
    unittest.main()
