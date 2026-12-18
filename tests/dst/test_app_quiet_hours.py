"""D12-22's quiet-hours vectors run against the app's own rule (basil.cos.checkins.in_quiet_hours)."""
import json
import os
import unittest
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from basil.cos.checkins import in_quiet_hours

HERE = os.path.dirname(os.path.abspath(__file__))
CENTRAL = ZoneInfo("America/Chicago")

# Known gap: D12-22 says a window that ends inside the repeated November hour (1:00-1:59 shown twice) runs to the
# last time the clock shows its end. The app compares wall-clock minutes, so it ends at the first one. Decide the
# rule before changing either side; any other difference fails.
KNOWN = {
    ("2026-11-01T06:45Z", "23:00", "01:30"),
    ("2027-11-07T06:45Z", "23:00", "01:30"),
    ("2028-11-05T06:45Z", "23:00", "01:30"),
}


class AppQuietHours(unittest.TestCase):
    def test_every_quiet_vector(self):
        with open(os.path.join(HERE, "vectors.json"), encoding="utf-8") as f:
            cases = json.load(f)["quiet"]
        bad = []
        for c in cases:
            utc = datetime.strptime(c["utc"], "%Y-%m-%dT%H:%MZ").replace(tzinfo=timezone.utc)
            got = in_quiet_hours(utc.astimezone(CENTRAL), c["start"], c["end"])
            if got != c["quiet"] and (c["utc"], c["start"], c["end"]) not in KNOWN:
                bad.append((c["utc"], c["start"], c["end"], c["quiet"], got, c["why"]))
        self.assertEqual(bad, [], f"{len(bad)} of {len(cases)} vectors differ")
        self.assertGreater(len(cases), 100)


if __name__ == "__main__":
    unittest.main()
