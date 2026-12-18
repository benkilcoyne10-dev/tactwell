"""start.sh runs under set -e, so when npm could not build the dashboard (no internet halfway, for one) the whole
start stopped and Tactwell never ran. Now it says so and starts without the dashboard, as it does with no npm.
Stand-in Python and npm on Linux; not a Mac."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mac_pretend as mp  # noqa: E402


@mp.linux_only
class StartShDashboard(unittest.TestCase):
    def test_a_failed_dashboard_build_still_starts_tactwell(self):
        with tempfile.TemporaryDirectory() as t:
            box = mp.PretendDevBox(Path(t), {"python3": "3.12"}, npm_exit=1)
            done = box.run()
            self.assertEqual(done.returncode, 0, mp.text(done))
            self.assertIn("The dashboard could not be built", mp.text(done))
            self.assertIn("basil serve ran with Python 3.12", mp.text(done))
            self.assertIn("npm ci", box.calls.read_text(encoding="utf-8"))

    def test_a_good_build_is_not_reported(self):
        with tempfile.TemporaryDirectory() as t:
            box = mp.PretendDevBox(Path(t), {"python3": "3.12"}, npm_exit=0)
            done = box.run()
            self.assertEqual(done.returncode, 0, mp.text(done))
            self.assertNotIn("could not be built", mp.text(done))


if __name__ == "__main__":
    unittest.main()
