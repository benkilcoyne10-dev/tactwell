import os
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "workout"))

import fuzz_import  # noqa: E402
import fuzz as wfuzz  # noqa: E402  (the D11-27 fuzzer, copied)

ENV = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")


class SavedCrashes(unittest.TestCase):
    """Every crash input the fuzzer found is a test: it fails the D12-1 copy the same way and passes the fix."""

    def setUp(self):
        self.corpus = fuzz_import.read_corpus()

    def test_corpus_has_all_three_importers(self):
        self.assertEqual({c["target"] for c in self.corpus}, {"apple", "whoop", "garmin"})
        self.assertGreaterEqual(len(self.corpus), 10)

    def test_each_crash_fails_the_original_the_same_way(self):
        for c in self.corpus:
            with self.subTest(target=c["target"], kind=c["kind"], rule=c["msg"]):
                r = fuzz_import.run_one(c["target"], c["file"], c["input"], fixed=False)
                self.assertIsNotNone(r)
                self.assertEqual((r["kind"], r["where"]), (c["kind"], c["where"]))

    def test_each_crash_passes_the_fixed_copy(self):
        for c in self.corpus:
            with self.subTest(target=c["target"], kind=c["kind"], rule=c["msg"]):
                self.assertIsNone(fuzz_import.run_one(c["target"], c["file"], c["input"], fixed=True))


class Seeds(unittest.TestCase):
    def test_unchanged_seeds_pass_both_copies(self):
        for t in fuzz_import.TARGETS:
            rel = fuzz_import.SEEDS[t][0]
            text = fuzz_import.seed_text(rel)
            self.assertIsNone(fuzz_import.run_one(t, rel, text, fixed=False), t)
            self.assertIsNone(fuzz_import.run_one(t, rel, text, fixed=True), t)

    def test_fixed_copies_mark_every_change(self):
        for name in ("apple_health.py", "whoop.py", "garmin.py"):
            with open(os.path.join(ROOT, "importers", "fixed", name), encoding="utf-8") as f:
                self.assertIn("FUZZ2 FIX", f.read(), name)


class Rules(unittest.TestCase):
    def test_oracle_catches_bad_rows(self):
        good = {"date": "2026-03-04", "sleep_minutes": 400, "workouts": [
            {"start_local": "2026-03-04T07:00", "utc_offset": "-06:00", "minutes": 30, "km": 5, "kcal": 300}]}
        fuzz_import.oracle([good])
        bad = [dict(good, date="2026-02-30"), dict(good, sleep_minutes=1441), dict(good, steps=-1),
               dict(good, resting_hr_bpm=float("nan")),
               dict(good, workouts=[dict(good["workouts"][0], utc_offset="+14:30")]),
               dict(good, workouts=[dict(good["workouts"][0], start_local="2026-03-04 07:00")])]
        for row in bad:
            with self.assertRaises(fuzz_import.Broken):
                fuzz_import.oracle([row])

    def test_short_run_of_fixed_copies_is_clean(self):
        for t in fuzz_import.TARGETS:
            self.assertEqual(fuzz_import.fuzz(t, 150, 11, fixed=True, do_shrink=False), [], t)

    def test_same_seed_same_inputs(self):
        a = list(fuzz_import.inputs("whoop", 20, 3))
        b = list(fuzz_import.inputs("whoop", 20, 3))
        self.assertEqual(a, b)


class Workout(unittest.TestCase):
    """The D11-27 fuzzer, run again on the D11-12 workout parser."""

    def test_known_bug_still_in_original_and_fixed_copy_clean(self):
        out, bucket, _ = wfuzz.run_one("workout", "ran 10 miles in 99:99", fixed=False)
        self.assertEqual(out, "crash")
        self.assertIn("60 or more", bucket)
        self.assertEqual(wfuzz.run_one("workout", "ran 10 miles in 99:99", fixed=True)[0], "pass")

    def test_fixed_workout_parser_short_run(self):
        r = subprocess.run([sys.executable, "-B", os.path.join(ROOT, "workout", "fuzz.py"), "run", "--target",
                            "workout", "--n", "300", "--seed", "9", "--fixed"], capture_output=True, text=True,
                           env=ENV, timeout=300)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("0 crash kinds", r.stdout)


if __name__ == "__main__":
    unittest.main()
