"""lsof without sudo lists only this account's programs on a Mac. When another account (or a system service) holds
the port, install.sh went ahead, then the server could not start. Pretend Mac on Linux: the stand-in lsof sees
nothing while a real listener holds the port."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mac_pretend as mp  # noqa: E402

HIDDEN = "used by a program this Mac account cannot see"


@mp.linux_only
class HiddenPortOwner(unittest.TestCase):
    def test_install_stops_before_downloading(self):
        with tempfile.TemporaryDirectory() as t:
            mac = mp.PretendMac(Path(t))
            other = mp.hold_port(mac.port)
            try:
                done = mac.install(FAKE_LSOF_BLIND="1")
            finally:
                other.close()
                mac.stop()
            self.assertEqual(done.returncode, 1)
            self.assertIn(HIDDEN, mp.text(done))
            self.assertFalse((mac.root / "python").exists(), "it downloaded and unpacked before finding out")

    def test_start_says_why_it_cannot_start(self):
        with tempfile.TemporaryDirectory() as t:
            mac = mp.PretendMac(Path(t))
            self.assertEqual(mac.install(TACTWELL_NO_OPEN="1").returncode, 0)
            mac.tool("stop")
            with mp.hold_port(mac.port):
                try:
                    done = mac.tool("start", FAKE_LSOF_BLIND="1", TACTWELL_NO_OPEN="1")
                finally:
                    mac.stop()
            self.assertEqual(done.returncode, 1)
            self.assertIn(HIDDEN, mp.text(done))

    def test_a_free_port_still_installs(self):
        with tempfile.TemporaryDirectory() as t:
            mac = mp.PretendMac(Path(t))
            try:
                done = mac.install(FAKE_LSOF_BLIND="1", TACTWELL_NO_OPEN="1")
                self.assertEqual(done.returncode, 0, mp.text(done))
            finally:
                mac.stop()


if __name__ == "__main__":
    unittest.main()
