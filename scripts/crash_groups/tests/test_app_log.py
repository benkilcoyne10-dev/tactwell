"""The grouper reads basil.log as basil/__main__.py writes it."""
import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

import crashes as C  # noqa: E402

FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"


class AppLog(unittest.TestCase):
    def test_the_app_still_logs_in_this_format(self):
        main = os.path.join(os.path.dirname(os.path.dirname(HERE)), "basil", "__main__.py")
        with open(main, encoding="utf-8") as f:
            self.assertEqual(re.findall(r'format="(%\(asctime\)s[^"]*)"', f.read()), [FORMAT])

    def test_two_turns_with_the_same_bug_are_one_group(self):
        block = ("{time} ERROR basil.voice: turn failed\nTraceback (most recent call last):\n"
                 '  File "C:\\Users\\someone\\basil\\basil\\app.py", line 10, in run\n    x()\nKeyError: {key!r}\n')
        report = C.Report()
        report.add_text("2026-12-11 21:04:05,123 INFO basil.app: ready\n"
                        + block.format(time="2026-12-11 21:04:06,123", key="a")
                        + "2026-12-11 21:04:07,000 INFO basil.app: still here\n"
                        + block.format(time="2026-12-11 21:05:06,456", key="b"))
        self.assertEqual((report.total, len(report.groups), report.unparsed), (2, 1, 0))


if __name__ == "__main__":
    unittest.main()
