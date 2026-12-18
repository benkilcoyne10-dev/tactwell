"""The Mac scripts check Tactwell's own page at 127.0.0.1 with curl. With a proxy set in the shell (http_proxy or
ALL_PROXY) curl sends even that through the proxy, so a running Tactwell looked stopped. Pretend Mac on Linux."""
import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mac_pretend as mp  # noqa: E402

NOWHERE = "http://127.0.0.1:9"  # a proxy address nothing answers on: no network is used


@mp.linux_only
class LocalChecksSkipProxy(unittest.TestCase):
    def test_status_sees_a_running_tactwell_with_a_proxy_set(self):
        with tempfile.TemporaryDirectory() as t:
            mac = mp.PretendMac(Path(t))
            try:
                self.assertEqual(mac.install().returncode, 0)
                for name in ("http_proxy", "ALL_PROXY", "all_proxy"):
                    done = mac.tool("status", **{name: NOWHERE})
                    self.assertEqual(done.returncode, 0, name + ": " + mp.text(done))
                    self.assertIn("running at", mp.text(done))
            finally:
                mac.stop()


class EveryLocalCurlSkipsTheProxy(unittest.TestCase):
    def test_each_curl_to_this_mac_has_noproxy(self):
        for name in ("install.sh", "Start Tactwell.command"):
            for line in (mp.MAC / name).read_text(encoding="utf-8").splitlines():
                if re.search(r"\bcurl\b", line) and ("127.0.0.1" in line or "$URL" in line):
                    self.assertIn("--noproxy '*'", line, f"{name}: {line.strip()}")


if __name__ == "__main__":
    unittest.main()
