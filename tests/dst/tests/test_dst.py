import datetime as dt
import json
import os
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import check_impl  # noqa: E402
import dst  # noqa: E402
import make_vectors  # noqa: E402

D = dt.date
U = dt.datetime


def vectors():
    with open(os.path.join(HERE, "vectors.json"), encoding="utf-8") as f:
        return json.load(f)


class HandChecked(unittest.TestCase):
    """Values worked out by hand from the US rules, not from the code."""

    def test_change_days(self):
        self.assertEqual(dst.dst_bounds(2026), (U(2026, 3, 8, 8), U(2026, 11, 1, 7)))
        self.assertEqual(dst.dst_bounds(2027), (U(2027, 3, 14, 8), U(2027, 11, 7, 7)))
        self.assertEqual(dst.dst_bounds(2028), (U(2028, 3, 12, 8), U(2028, 11, 5, 7)))

    def test_jump_and_fall_back(self):
        self.assertEqual(dst.to_local(U(2026, 3, 8, 7, 59)), (U(2026, 3, 8, 1, 59), "CST"))
        self.assertEqual(dst.to_local(U(2026, 3, 8, 8, 0)), (U(2026, 3, 8, 3, 0), "CDT"))
        self.assertEqual(dst.to_local(U(2026, 11, 1, 6, 59)), (U(2026, 11, 1, 1, 59), "CDT"))
        self.assertEqual(dst.to_local(U(2026, 11, 1, 7, 0)), (U(2026, 11, 1, 1, 0), "CST"))

    def test_missing_and_repeated_wall_times(self):
        self.assertEqual(dst.kind(U(2026, 3, 8, 2, 30)), "gap")
        self.assertEqual(dst.kind(U(2026, 11, 1, 1, 30)), "twice")
        self.assertEqual(dst.kind(U(2026, 11, 1, 2, 30)), "normal")
        self.assertEqual(dst.at(D(2026, 3, 8), "02:30"), U(2026, 3, 8, 8, 0))      # happens at the jump
        self.assertEqual(dst.at(D(2026, 11, 1), "01:30"), U(2026, 11, 1, 6, 30))   # first, CDT
        self.assertEqual(dst.at(D(2026, 11, 1), "01:30", "last"), U(2026, 11, 1, 7, 30))

    def test_night_lengths(self):
        def mins(night, s, e):
            a, b = dst.quiet_window(night, s, e)
            return (b - a).total_seconds() / 60
        self.assertEqual(mins(D(2026, 3, 7), "22:00", "07:00"), 480)    # an hour short
        self.assertEqual(mins(D(2026, 10, 31), "22:00", "07:00"), 600)  # an hour long
        self.assertEqual(mins(D(2026, 3, 15), "22:00", "07:00"), 540)
        self.assertEqual(mins(D(2026, 3, 7), "21:00", "06:30"), 510)
        self.assertEqual(mins(D(2026, 10, 31), "23:00", "01:30"), 210)  # 23:00 CDT to the second 1:30
        self.assertIsNone(dst.quiet_window(D(2026, 3, 7), "07:00", "07:00"))

    def test_quiet_does_not_flicker_in_repeated_hour(self):
        for minute in range(0, 150, 10):     # 23:00 CDT .. 1:30 CST
            t = U(2026, 11, 1, 4) + dt.timedelta(minutes=minute)
            self.assertTrue(dst.is_quiet(t, "23:00", "01:30"), t)
        self.assertFalse(dst.is_quiet(U(2026, 11, 1, 7, 30), "23:00", "01:30"))

    def test_bedtime(self):
        # 9 PM bedtime: the night of the March change is 23 hours after the night before.
        f = dst.next_fire(U(2026, 3, 7, 18), "21:00")
        self.assertEqual(f, U(2026, 3, 8, 3))          # 21:00 CST
        self.assertEqual(dst.next_fire(f, "21:00"), U(2026, 3, 9, 2))  # 21:00 CDT, 23 hours later
        f = dst.next_fire(U(2026, 10, 31, 17), "21:00")
        self.assertEqual(dst.next_fire(f, "21:00") - f, dt.timedelta(hours=25))

    def test_reminder_fires_once_in_repeated_hour(self):
        first = dst.next_fire(U(2026, 11, 1, 4), "01:30")
        self.assertEqual(first, U(2026, 11, 1, 6, 30))
        self.assertEqual(dst.next_fire(first, "01:30"), U(2026, 11, 2, 7, 30))

    def test_ramp_is_real_minutes(self):
        # 45-minute ramp ending at 02:30 on the March day: ends at the jump (08:00 UTC), starts 07:15 UTC (1:15 CST).
        self.assertEqual(dst.ramp_level(U(2026, 3, 8, 7, 15), D(2026, 3, 8), "02:30", 45), 0)
        self.assertEqual(dst.ramp_level(U(2026, 3, 8, 7, 30), D(2026, 3, 8), "02:30", 45), 33)
        self.assertEqual(dst.ramp_level(U(2026, 3, 8, 8, 0), D(2026, 3, 8), "02:30", 45), 100)
        # 90-minute ramp ending 03:15 CDT (08:15 UTC) starts 06:45 UTC, which is 00:45 CST.
        self.assertEqual(dst.ramp_level(U(2026, 3, 8, 7, 30), D(2026, 3, 8), "03:15", 90), 50)


class AgainstSystemTzData(unittest.TestCase):
    def test_matches_zoneinfo_every_15_minutes_near_changes(self):
        try:
            from zoneinfo import ZoneInfo
            z = ZoneInfo("America/Chicago")
        except Exception:
            self.skipTest("no time zone data on this machine (normal on Windows without tzdata)")
        utc = dt.timezone.utc
        n = 0
        for y in (2026, 2027, 2028):
            for edge in dst.dst_bounds(y):
                for k in range(-4 * 30, 4 * 30):
                    t = edge + dt.timedelta(minutes=15 * k)
                    want = t.replace(tzinfo=utc).astimezone(z)
                    local, abbr = dst.to_local(t)
                    self.assertEqual((local, abbr), (want.replace(tzinfo=None), want.tzname()), t)
                    n += 1
        self.assertEqual(n, 1440)

    def test_matches_zoneinfo_hourly_all_year(self):
        try:
            from zoneinfo import ZoneInfo
            z = ZoneInfo("America/Chicago")
        except Exception:
            self.skipTest("no time zone data on this machine")
        t = U(2026, 1, 1)
        while t < U(2029, 1, 1):
            want = t.replace(tzinfo=dt.timezone.utc).astimezone(z).replace(tzinfo=None)
            self.assertEqual(dst.to_local(t)[0], want, t)
            t += dt.timedelta(hours=1)


class Vectors(unittest.TestCase):
    def test_file_is_current(self):
        with open(os.path.join(HERE, "vectors.json"), encoding="utf-8") as f:
            self.assertEqual(f.read(), make_vectors.text())

    def test_reference_passes_all(self):
        res = check_impl.check(dst, vectors())
        for g, (ok, bad, notes) in res.items():
            self.assertEqual(bad, 0, notes)
            self.assertGreater(ok, 0)

    def test_sizes(self):
        v = vectors()
        self.assertEqual(len(v["bounds"]), 3)
        self.assertGreaterEqual(len(v["quiet"]), 300)
        self.assertGreaterEqual(len(v["ramp"]), 150)
        self.assertTrue(all("why" in c for g in ("quiet", "ramp", "next_fire") for c in v[g]))

    def test_catches_naive_wall_clock_math(self):
        naive = check_impl.load(os.path.join(HERE, "tests", "naive_impl.py"))
        res = check_impl.check(naive, vectors())
        self.assertIsNone(res["ramp"])
        self.assertGreater(res["quiet"][1], 0)
        self.assertGreater(res["next_fire"][1], 0)
        self.assertEqual(res["to_local"][1], 0)

    def test_cli(self):
        r = subprocess.run([sys.executable, "-B", os.path.join(HERE, "check_impl.py")],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("all vectors pass", r.stdout)
        r = subprocess.run([sys.executable, "-B", os.path.join(HERE, "check_impl.py"),
                            os.path.join(HERE, "tests", "naive_impl.py")], capture_output=True, text=True)
        self.assertEqual(r.returncode, 1)
        self.assertIn("ramp: skipped", r.stdout)


if __name__ == "__main__":
    unittest.main()
