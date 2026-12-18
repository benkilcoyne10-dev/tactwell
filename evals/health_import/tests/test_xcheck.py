"""Cross-check of the three health importers behind one schema. Synthetic data only."""
import ast
import datetime as dt
import json
import os
import re
import subprocess
import sys
import tempfile
import types
import unittest
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import make_same  # noqa: E402
import normalize  # noqa: E402
import xcheck  # noqa: E402


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


# Merged with D12-21: importers/fixed holds D12-21's copies and importers/orig holds D12-1's fixed copies.
# The Round 11 originals and their 41-disagreement "before" test were dropped with them.
class Agree(unittest.TestCase):
    def test_fixed_importers_agree_with_the_truth_utc_whoop(self):
        self.assertEqual(xcheck.run("fixed", "utc"), [])

    def test_fixed_importers_agree_with_the_truth_local_whoop(self):
        self.assertEqual(xcheck.run("fixed", "local"), [])



class Schema(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="xc-")
        make_same.build(cls.tmp)
        tz = dt.timedelta(hours=-6)
        cls.rows = {s: normalize.load(s, [os.path.join(cls.tmp, f)], tz=tz)[0]
                    for s, f in (("apple", "apple_export.xml"), ("whoop", "whoop.zip"), ("garmin", "garmin.zip"))}

    def test_every_row_has_exactly_the_schema_fields(self):
        doc = json.loads(read("schema.json"))
        self.assertEqual(set(doc["day_fields"]), set(normalize.FIELDS))
        for rows in self.rows.values():
            for r in rows:
                self.assertEqual(list(r), normalize.FIELDS)
                for w in r["workouts"]:
                    self.assertEqual(set(w), set(doc["workout_fields"]))
                    self.assertIn(w["type"], doc["activity_types"])

    def test_missing_is_null_not_zero(self):
        self.assertTrue(all(r["steps"] is None for r in self.rows["whoop"]))
        self.assertTrue(all(r["nap_minutes"] is None for r in self.rows["garmin"]))
        self.assertTrue(all(r["hrv_ms"] is None for r in self.rows["garmin"]))

    def test_hrv_keeps_its_method(self):
        self.assertEqual({r["hrv_method"] for r in self.rows["apple"]}, {"sdnn"})
        self.assertEqual({r["hrv_method"] for r in self.rows["whoop"]}, {"rmssd"})
        c = normalize.combine(self.rows)
        self.assertTrue(all(row["hrv"]["method"] == "rmssd" and row["hrv_from"] == "whoop" for row in c))
        only_apple = normalize.combine({"apple": self.rows["apple"]})
        self.assertEqual(only_apple[0]["hrv"], {"ms": 45, "method": "sdnn"})

    def test_combine_names_its_source_and_keeps_one_copy_of_a_workout(self):
        c = {r["date"]: r for r in normalize.combine(self.rows)}
        self.assertEqual(c["2026-03-02"]["steps_from"], "apple")
        self.assertEqual(c["2026-03-02"]["sleep_minutes_from"], "whoop")
        self.assertEqual(c["2026-03-02"]["awake_minutes_from"], "garmin")
        self.assertEqual(len(c["2026-03-05"]["workouts"]), 1)
        self.assertEqual(c["2026-03-05"]["workouts"][0]["source"], "apple")
        self.assertEqual(c["2026-03-07"]["workouts"][0]["start_local"], "2026-03-07T23:20")

    def test_activity_names_map_to_one_vocabulary(self):
        for name, kind in (("Running", "running"), ("TraditionalStrengthTraining", "strength"),
                           ("strength_training", "strength"), ("Weightlifting", "strength"), ("road_biking", "cycling"),
                           ("Lap Swimming", "swimming"), ("Underwater Basket Weaving", "other")):
            self.assertEqual(normalize.activity_type(name), kind, name)

    def test_a_start_with_no_date_is_refused(self):
        with self.assertRaises(ValueError):
            normalize.workout("running", "17:00", None, 30, 5, 300)


class Fixes(unittest.TestCase):
    def mods(self):
        return normalize.importers("fixed")

    def test_every_fix_is_marked_and_listed(self):
        text = "".join(read("importers", "fixed", f) for f in ("apple_health.py", "whoop.py", "garmin.py"))
        nums = {int(n) for n in re.findall(r"XCHECK FIX (\d+)", text)}
        self.assertEqual(nums, set(range(1, 9)))
        doc = read("FIXES-xcheck.md")
        for n in range(1, 9):
            self.assertIn("| %d |" % n, doc)

    def test_orig_holds_the_d12_1_copies_without_the_fuzz_fixes(self):
        self.assertNotIn("FUZZ2", "".join(read("importers", "orig", f) for f in ("apple_health.py", "whoop.py", "garmin.py")))

    def test_whoop_utc_time_without_a_time_zone_is_kept_and_flagged(self):
        w = self.mods()["whoop"]
        self.assertEqual(w.when("2026-03-08 07:20:00Z"), dt.datetime(2026, 3, 8, 7, 20))
        self.assertTrue(w.utc_only("2026-03-08 07:20:00Z", ""))
        self.assertFalse(w.utc_only("2026-03-08 07:20:00Z", "UTC-08:00"))
        self.assertEqual(w.when("2026-03-08 07:20:00Z", "UTC-08:00"), dt.datetime(2026, 3, 7, 23, 20))
        self.assertEqual(w.when("2026-03-07 23:20:00-08:00"), dt.datetime(2026, 3, 7, 23, 20))
        self.assertEqual(w.offset_of("-0530"), -dt.timedelta(hours=5, minutes=30))

    def test_garmin_utc_only_start_is_explicit(self):
        tmp = tempfile.mkdtemp(prefix="xc-")
        make_same.build(tmp)
        g = self.mods()["garmin"]
        days, rep = g.read([os.path.join(tmp, "garmin.zip")])
        self.assertEqual(rep["skipped"].get("start only in UTC, no --tz (kept at +00:00)"), 1)
        acts = [(a["start"], a["utc_offset"]) for d in days for a in d["activities"]]
        self.assertIn(("2026-03-05T13:00", "+00:00"), acts)
        days, rep = g.read([os.path.join(tmp, "garmin.zip")], default_tz=dt.timedelta(hours=-6))
        acts = [(a["start"], a["utc_offset"]) for d in days for a in d["activities"]]
        self.assertIn(("2026-03-05T07:00", "-06:00"), acts)
        self.assertIn(("2026-03-03T17:00", None), acts)

    def test_garmin_reads_one_json_file_at_a_time(self):
        files, skipped = self.mods()["garmin"].gather([])
        self.assertIsInstance(files, types.GeneratorType)

    def test_apple_nap_rule(self):
        a = self.mods()["apple"]
        s = a.Days()
        tz = dt.timezone(dt.timedelta(hours=-6))
        night = (dt.datetime(2026, 3, 1, 23, 0, tzinfo=tz), dt.datetime(2026, 3, 2, 6, 0, tzinfo=tz))
        late = (dt.datetime(2026, 3, 2, 5, 0, tzinfo=tz), dt.datetime(2026, 3, 2, 11, 0, tzinfo=tz))   # 6 h: not a nap
        nap = (dt.datetime(2026, 3, 2, 15, 0, tzinfo=tz), dt.datetime(2026, 3, 2, 15, 30, tzinfo=tz))
        for span in (night, late, nap):
            s.add_sleep(span[0], span[1], "HKCategoryValueSleepAnalysisAsleepUnspecified", "w")
        out = a.summarize(s)[0]
        self.assertEqual(out["nap_minutes"], 30)
        self.assertEqual(out["sleep_minutes"], 12 * 60)


class Memory(unittest.TestCase):
    @unittest.skipIf(sys.platform == "win32", "memcheck reads peak memory with the resource module (Linux and macOS)")
    def test_small_constant_memory(self):
        r = subprocess.run([sys.executable, "-B", os.path.join(ROOT, "memcheck.py"), "2", "20"],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("constant memory: yes", r.stdout)

    @unittest.skipUnless(os.environ.get("XCHECK_BIG_MB"), "set XCHECK_BIG_MB=500 to run the big file")
    def test_big_constant_memory(self):
        r = subprocess.run([sys.executable, "-B", os.path.join(ROOT, "memcheck.py"), "20",
                            os.environ["XCHECK_BIG_MB"]], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


class Package(unittest.TestCase):
    def test_name_rules_and_stdlib_only(self):
        old = re.compile(r"\b(" + r"ba" + r"sil|" + r"h" + r"ud)\b|" + r"87" + r"65", re.I)
        own = {"make_same", "normalize", "xcheck", "memcheck", "fuzz_import", "fuzz", "seeds", "crash_corpus",
               "apple_health", "garmin", "whoop", "workout_log"}
        for dp, dn, fn in os.walk(ROOT):
            dn[:] = [x for x in dn if x != "__pycache__"]
            for f in fn:
                if not f.endswith((".py", ".md", ".json")):
                    continue
                text = read(os.path.relpath(os.path.join(dp, f), ROOT))
                self.assertLessEqual(text.count("Tact" + "well"), 1, f)
                self.assertIsNone(old.search(text), f)
                if f.endswith(".py"):
                    for node in ast.walk(ast.parse(text)):
                        if isinstance(node, (ast.Import, ast.ImportFrom)):
                            names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module]
                            for n in names:
                                if n in own:
                                    continue
                                self.assertIn((n or "").split(".")[0], sys.stdlib_module_names, f)


if __name__ == "__main__":
    unittest.main()
