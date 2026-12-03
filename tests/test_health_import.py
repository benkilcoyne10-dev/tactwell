import io
import json
import os
import re
import shutil
import socket
import sqlite3
import stat
import tempfile
import tracemalloc
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from datetime import date
from unittest import mock

import pytest
from aiohttp.test_utils import TestClient, TestServer

from basil.app import BasilApp
from basil.db import Database
from basil.integrations import health_import as H
from basil.integrations.health import HealthStore
from basil.server import create_app
from tests.conftest import FakeAnthropic


class LiveStore(HealthStore):
    """The app's own store on a throwaway database, with the two readers the tests use."""

    def __init__(self, folder):
        super().__init__(Database(os.path.join(folder, "health.db")))
        self.one, self.rows, self.close = self.db.one, self.db.query, self.db.close


# A made-up export, shaped like the Health app's export.xml: an internal DTD with element and attribute
# declarations (no entities), then Record and Workout elements. All values are invented.
HEAD = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE HealthData [
<!ELEMENT HealthData (ExportDate,Me,(Record|Workout)*)>
<!ATTLIST HealthData locale CDATA #REQUIRED>
<!ELEMENT Record (MetadataEntry*)>
<!ATTLIST Record type CDATA #REQUIRED sourceName CDATA #REQUIRED unit CDATA #IMPLIED
  startDate CDATA #REQUIRED endDate CDATA #REQUIRED value CDATA #IMPLIED>
]>
<HealthData locale="en_US">
 <ExportDate value="2026-11-30 08:00:00 -0600"/>
 <Me HKCharacteristicTypeIdentifierBiologicalSex="HKBiologicalSexNotSet"/>
"""
TAIL = "</HealthData>\n"
W, P = "Sample Watch", "Sample Phone"


def rec(t, start, end, value=None, unit=None, src=W):
    attrs = f'type="{t}" sourceName="{src}" startDate="{start}" endDate="{end}"'
    if unit is not None:
        attrs += f' unit="{unit}"'
    if value is not None:
        attrs += f' value="{value}"'
    return f" <Record {attrs}/>\n"


def sleep(stage, start, end, src=W):
    return rec(H.SLEEP, start, end, f"HKCategoryValueSleepAnalysis{stage}", src=src)


def night(day_before, day, off="-0600", src=W):
    """22:30 to 06:30: 2 h core, 1.5 h deep, 0.5 h awake, 2 h REM, 2 h core (7.5 h asleep)."""
    return "".join([
        sleep("AsleepCore", f"{day_before} 22:30:00 {off}", f"{day_before} 23:59:00 {off}", src),
        sleep("AsleepCore", f"{day_before} 23:59:00 {off}", f"{day} 00:30:00 {off}", src),
        sleep("AsleepDeep", f"{day} 00:30:00 {off}", f"{day} 02:00:00 {off}", src),
        sleep("Awake", f"{day} 02:00:00 {off}", f"{day} 02:30:00 {off}", src),
        sleep("AsleepREM", f"{day} 02:30:00 {off}", f"{day} 04:30:00 {off}", src),
        sleep("AsleepCore", f"{day} 04:30:00 {off}", f"{day} 06:30:00 {off}", src),
    ])


def standard_body():
    b = night("2026-11-19", "2026-11-20")
    # the phone also logged the night, in bed and unspecified asleep: never added to the watch's night
    b += sleep("InBed", "2026-11-19 22:00:00 -0600", "2026-11-20 07:00:00 -0600", P)
    b += sleep("AsleepUnspecified", "2026-11-19 22:40:00 -0600", "2026-11-20 06:40:00 -0600", P)
    # an afternoon nap on the 20th: left out
    b += sleep("AsleepCore", "2026-11-20 14:00:00 -0600", "2026-11-20 14:40:00 -0600")
    # steps from both phone and watch: the larger single source wins
    b += rec(H.STEPS, "2026-11-20 08:00:00 -0600", "2026-11-20 09:00:00 -0600", 4000, "count", P)
    b += rec(H.STEPS, "2026-11-20 12:00:00 -0600", "2026-11-20 13:00:00 -0600", 2500, "count", P)
    b += rec(H.STEPS, "2026-11-20 08:00:00 -0600", "2026-11-20 09:00:00 -0600", 5200, "count", W)
    b += rec(H.RHR, "2026-11-20 05:00:00 -0600", "2026-11-20 05:00:00 -0600", 54, "count/min")
    b += rec(H.RHR, "2026-11-20 21:00:00 -0600", "2026-11-20 21:00:00 -0600", 56, "count/min")
    b += rec(H.HRV, "2026-11-20 03:00:00 -0600", "2026-11-20 03:01:00 -0600", 40, "ms")
    b += rec(H.HRV, "2026-11-20 04:00:00 -0600", "2026-11-20 04:01:00 -0600", 50, "ms")
    # a day with steps only: everything else stays missing
    b += rec(H.STEPS, "2026-11-21 10:00:00 -0600", "2026-11-21 11:00:00 -0600", 812, "count", P)
    # older workout style: attributes on the element
    b += (' <Workout workoutActivityType="HKWorkoutActivityTypeRunning" duration="32.5" durationUnit="min" '
          'totalEnergyBurned="360" totalEnergyBurnedUnit="kcal" sourceName="Sample Watch" '
          'startDate="2026-11-20 17:30:00 -0600" endDate="2026-11-20 18:02:30 -0600"/>\n')
    # newer workout style: WorkoutStatistics children, energy in kJ
    b += (' <Workout workoutActivityType="HKWorkoutActivityTypeTraditionalStrengthTraining" duration="0.9" '
          'durationUnit="hr" sourceName="Sample Watch" startDate="2026-11-21 06:15:00 -0600" '
          'endDate="2026-11-21 07:09:00 -0600">\n'
          '  <WorkoutStatistics type="HKQuantityTypeIdentifierActiveEnergyBurned" startDate="2026-11-21 06:15:00 -0600" '
          'endDate="2026-11-21 07:09:00 -0600" sum="1715.4" unit="kJ"/>\n'
          '  <WorkoutStatistics type="HKQuantityTypeIdentifierHeartRate" startDate="2026-11-21 06:15:00 -0600" '
          'endDate="2026-11-21 07:09:00 -0600" average="128.4" minimum="90" maximum="162" unit="count/min"/>\n'
          ' </Workout>\n')
    return b


class Tmp(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d)

    def zipped(self, xml, inner="apple_health_export/export.xml", name="export.zip", extra=()):
        p = os.path.join(self.d, name)
        with zipfile.ZipFile(p, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr(inner, xml)
            for n, data in extra:
                z.writestr(n, data)
        return p

    def apple(self, body, **kw):
        return H.parse_apple(self.zipped(HEAD + body + TAIL), **kw)


class Apple(Tmp):
    def setUp(self):
        super().setUp()
        self.r = self.apple(standard_body())

    def test_night_goes_to_wake_day_with_stages(self):
        d = self.r["days"]["2026-11-20"]
        self.assertEqual(d["sleep_hours"], 7.5)
        self.assertEqual(d["sleep_light_hours"], 4.0)
        self.assertEqual(d["sleep_deep_hours"], 1.5)
        self.assertEqual(d["sleep_rem_hours"], 2.0)
        self.assertEqual(d["sleep_awake_hours"], 0.5)
        self.assertNotIn("2026-11-19", self.r["days"])

    def test_phone_night_and_nap_not_added(self):
        self.assertEqual(self.r["days"]["2026-11-20"]["sleep_hours"], 7.5)
        self.assertTrue(any("naps" in n for n in self.r["notes"]))
        self.assertTrue(any("more than one source" in n for n in self.r["notes"]))

    def test_steps_largest_source_not_sum(self):
        self.assertEqual(self.r["days"]["2026-11-20"]["steps"], 6500)

    def test_resting_hr_and_hrv_daily_mean(self):
        d = self.r["days"]["2026-11-20"]
        self.assertEqual(d["resting_hr"], 55)
        self.assertEqual(d["hrv"], 45)
        self.assertTrue(any("SDNN" in n for n in self.r["notes"]))

    def test_missing_stays_missing(self):
        self.assertEqual(self.r["days"]["2026-11-21"], {"steps": 812})
        self.assertNotIn("sleep_score", self.r["days"]["2026-11-20"])

    def test_workouts_both_styles(self):
        run, lift = self.r["workouts"]
        self.assertEqual(run, {"date": "2026-11-20", "start": "17:30", "kind": "Running", "duration_min": 32.5,
                               "avg_hr": None, "calories": 360})
        self.assertEqual(lift["kind"], "Traditional Strength Training")
        self.assertEqual(lift["duration_min"], 54.0)
        self.assertEqual(lift["calories"], 410)
        self.assertEqual(lift["avg_hr"], 128)

    def test_since_filter(self):
        r = self.apple(standard_body(), since=date(2026, 11, 21))
        self.assertEqual(sorted(r["days"]), ["2026-11-21"])
        self.assertEqual(len(r["workouts"]), 1)

    def test_offset_decides_the_day(self):
        body = rec(H.STEPS, "2026-11-20 23:30:00 +0100", "2026-11-20 23:45:00 +0100", 100, "count")
        body += rec(H.STEPS, "2026-11-21 00:10:00 -0500", "2026-11-21 00:20:00 -0500", 50, "count")
        r = self.apple(body)
        self.assertEqual(r["days"], {"2026-11-20": {"steps": 100}, "2026-11-21": {"steps": 50}})

    def test_bad_dates_and_units_counted_not_guessed(self):
        body = rec(H.STEPS, "20 Nov 2026", "2026-11-20 09:00:00 -0600", 10, "count")
        body += rec(H.RHR, "2026-11-20 05:00:00 -0600", "2026-11-20 05:00:00 -0600", 1, "count/s")
        r = self.apple(body)
        self.assertEqual(r["days"], {})
        self.assertEqual(r["counts"]["skipped_bad_date"], 1)
        self.assertEqual(r["counts"]["skipped_unit"], 1)

    def test_deprecated_asleep_value_and_unspecified_only(self):
        body = sleep("Asleep", "2026-11-19 23:00:00 -0600", "2026-11-20 06:00:00 -0600", P)
        r = self.apple(body)
        self.assertEqual(r["days"]["2026-11-20"], {"sleep_hours": 7.0})

    def test_overlapping_samples_counted_once(self):
        body = sleep("AsleepCore", "2026-11-19 23:00:00 -0600", "2026-11-20 03:00:00 -0600")
        body += sleep("AsleepCore", "2026-11-20 02:00:00 -0600", "2026-11-20 06:00:00 -0600")
        self.assertEqual(self.apple(body)["days"]["2026-11-20"]["sleep_hours"], 7.0)

    def test_bare_export_xml_accepted(self):
        p = os.path.join(self.d, "export.xml")
        with open(p, "w", encoding="utf-8") as f:
            f.write(HEAD + standard_body() + TAIL)
        self.assertEqual(H.parse_apple(p)["days"], self.r["days"])


class AppleSafety(Tmp):
    def refused(self, path, words):
        with self.assertRaises(H.ImportRefused) as cm:
            H.parse_apple(path)
        self.assertIn(words, str(cm.exception))

    def test_entity_bomb_refused(self):
        xml = ('<?xml version="1.0"?>\n<!DOCTYPE HealthData [\n<!ENTITY a "aaaaaaaaaa">\n'
               '<!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;">\n]>\n<HealthData>&b;</HealthData>\n')
        self.refused(self.zipped(xml), "entities")

    def test_external_dtd_refused(self):
        xml = '<?xml version="1.0"?>\n<!DOCTYPE HealthData SYSTEM "http://example.invalid/x.dtd">\n<HealthData/>\n'
        self.refused(self.zipped(xml), "outside")

    def test_external_entity_refused(self):
        xml = ('<?xml version="1.0"?>\n<!DOCTYPE HealthData [<!ENTITY x SYSTEM "file:///etc/hostname">]>\n'
               '<HealthData>&x;</HealthData>\n')
        self.refused(self.zipped(xml), "entities")

    def test_wrong_root_and_broken_xml(self):
        self.refused(self.zipped('<?xml version="1.0"?><Other/>'), "not an Apple Health export")
        self.refused(self.zipped(HEAD + ' <Record type="x"'), "not valid XML")

    def test_unsafe_zip_paths(self):
        for inner in ("../export.xml", "/export.xml", "C:/export.xml", "a\\..\\export.xml", "a/./export.xml"):
            with self.subTest(inner=inner):
                p = os.path.join(self.d, "bad.zip")
                with zipfile.ZipFile(p, "w") as z:
                    zi = zipfile.ZipInfo("ok.txt")
                    z.writestr(zi, "x")
                    zi = zipfile.ZipInfo("placeholder")
                    zi.filename = inner
                    z.writestr(zi, HEAD + TAIL)
                self.refused(p, "unsafe path")
                os.remove(p)

    def test_link_entry_refused(self):
        p = os.path.join(self.d, "link.zip")
        with zipfile.ZipFile(p, "w") as z:
            zi = zipfile.ZipInfo("apple_health_export/export.xml")
            zi.external_attr = (stat.S_IFLNK | 0o777) << 16
            z.writestr(zi, "/etc/passwd")
        self.refused(p, "link")

    def test_zip_bomb_ratio_refused(self):
        p = self.zipped(HEAD + " " * (30 * 1024 * 1024) + TAIL)
        self.refused(p, "zip bomb")

    def test_no_or_two_export_xml(self):
        self.refused(self.zipped("x", inner="apple_health_export/export_cda.xml"), "no export.xml")
        self.refused(self.zipped(HEAD + TAIL, extra=[("other/export.xml", HEAD + TAIL)]), "more than one")

    def test_not_a_zip(self):
        p = os.path.join(self.d, "x.zip")
        with open(p, "wb") as f:
            f.write(b"not a zip")
        self.refused(p, "not a readable zip")

    def _peak(self, n):
        p = os.path.join(self.d, f"big{n}.zip")
        with zipfile.ZipFile(p, "w", zipfile.ZIP_DEFLATED) as z:
            with z.open("apple_health_export/export.xml", "w") as f:
                f.write(HEAD.encode())
                for i in range(n):
                    day = 1 + (i % 28)
                    f.write(rec(H.STEPS, f"2026-02-{day:02d} 10:00:00 -0600", f"2026-02-{day:02d} 10:01:00 -0600",
                                1, "count", P).encode())
                f.write(TAIL.encode())
        size = zipfile.ZipFile(p).infolist()[0].file_size
        tracemalloc.start()
        try:
            r = H.parse_apple(p)
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        self.assertEqual(sum(d["steps"] for d in r["days"].values()), n)
        return size, peak

    def test_streams_large_export_in_flat_memory(self):
        small_size, small_peak = self._peak(30000)
        big_size, big_peak = self._peak(150000)
        self.assertGreater(big_size, 25 * 1024 * 1024)
        # five times the data must not need noticeably more memory: the file is never held whole
        self.assertLess(big_peak, small_peak * 1.3, (small_size, small_peak, big_size, big_peak))
        self.assertLess(big_peak, big_size / 3)


# WHOOP: column names here are assumed from community descriptions of the export, not from official WHOOP
# documentation (see FORMATS.md). The parser matches them loosely: case, units and the BOM don't matter.
CYCLES = ("\ufeffCycle start time,Cycle end time,Cycle timezone,Recovery score %,Resting heart rate (bpm),"
          "Heart rate variability (ms),Skin temp (celsius),Day Strain,Sleep onset,Wake onset,Sleep performance %,"
          "Asleep duration (min),In bed duration (min),Light sleep duration (min),Deep (SWS) duration (min),"
          "REM duration (min),Awake duration (min)\n"
          "2026-11-19 22:41:00,2026-11-20 22:10:00,UTC-06:00,71,54,61,33.1,11.2,2026-11-19 22:41:00,"
          "2026-11-20 06:35:00,88,432,474,210,96,126,42\n"
          "2026-11-20 22:10:00,2026-11-21 23:00:00,UTC-06:00,,,,,9.0,2026-11-20 22:10:00,2026-11-21 05:58:00,,"
          "401,,,,,\n"
          "2026-11-21 23:00:00,,UTC-06:00,,,,,2.1,,,,,,,,,\n")
SLEEPS = ("Cycle start time,Sleep onset,Wake onset,Sleep performance %,Asleep duration (min),"
          "Light sleep duration (min),Deep (SWS) duration (min),REM duration (min),Awake duration (min),Nap\n"
          "2026-11-19 22:41:00,2026-11-19 22:41:00,2026-11-20 06:35:00,90,436,212,96,128,40,false\n"
          "2026-11-20 22:10:00,2026-11-20 14:00:00,2026-11-20 14:40:00,,38,30,0,8,2,true\n")
WORKOUTS = ("Cycle start time,Workout start time,Workout end time,Duration (min),Activity name,Activity Strain,"
            "Energy burned (cal),Max HR (bpm),Average HR (bpm)\n"
            "2026-11-19 22:41:00,2026-11-20 17:30:00,2026-11-20 18:02:00,32,Running,12.1,360,171,151\n"
            "2026-11-20 22:10:00,2026-11-21 06:15:00,2026-11-21 07:10:00,,Weightlifting,8.2,410,150,128\n")


class Whoop(Tmp):
    def parse(self, files):
        return H.parse_whoop_texts(files)

    def test_cycles_sleeps_workouts(self):
        r = self.parse([("physiological_cycles.csv", CYCLES), ("sleeps.csv", SLEEPS), ("workouts.csv", WORKOUTS)])
        d = r["days"]["2026-11-20"]
        self.assertEqual(d["resting_hr"], 54)
        self.assertEqual(d["hrv"], 61)
        self.assertEqual(d["sleep_hours"], round(436 / 60, 2))  # sleeps.csv detail wins over the cycle row
        self.assertEqual(d["sleep_score"], 90)
        self.assertEqual(d["sleep_deep_hours"], 1.6)
        self.assertNotIn("steps", d)
        self.assertEqual(r["days"]["2026-11-21"], {"sleep_hours": round(401 / 60, 2)})
        self.assertEqual(r["counts"]["naps_skipped"], 1)
        self.assertEqual(len(r["workouts"]), 2)
        self.assertEqual(r["workouts"][1]["duration_min"], 55.0)
        self.assertEqual(r["workouts"][0]["avg_hr"], 151)

    def test_cycles_alone_give_sleep_and_heart(self):
        r = self.parse([("physiological_cycles.csv", CYCLES)])
        d = r["days"]["2026-11-20"]
        self.assertEqual((d["sleep_hours"], d["sleep_score"], d["resting_hr"]), (7.2, 88, 54))
        self.assertEqual(len(r["days"]), 2)  # the open cycle with no sleep yet adds nothing

    def test_headers_matched_loosely_and_unused_reported(self):
        odd = CYCLES.replace("Resting heart rate (bpm)", "RESTING HEART RATE").replace("\ufeff", "")
        r = self.parse([("cycles.csv", odd)])
        self.assertEqual(r["days"]["2026-11-20"]["resting_hr"], 54)
        unused = r["files"][0]["unused_columns"]
        self.assertIn("Recovery score %", unused)
        self.assertIn("Day Strain", unused)

    def test_unrecognised_file_reported_and_nothing_refused_silently(self):
        r = self.parse([("journal_entries.csv", "Cycle start time,Question text,Answered yes\nx,y,z\n"),
                        ("sleeps.csv", SLEEPS)])
        self.assertEqual(r["files"][0]["kind"], "not recognised")
        with self.assertRaises(H.ImportRefused):
            self.parse([("journal_entries.csv", "a,b\n1,2\n")])

    def test_zip_input_and_unsafe_zip(self):
        p = self.zipped(CYCLES, inner="my_whoop_data/physiological_cycles.csv", name="w.zip",
                        extra=[("my_whoop_data/workouts.csv", WORKOUTS)])
        r = H.parse_whoop([p])
        self.assertEqual(len(r["workouts"]), 2)
        bad = self.zipped(CYCLES, inner="../cycles.csv", name="bad.zip")
        with self.assertRaises(H.ImportRefused):
            H.parse_whoop([bad])

    def test_bad_wake_date_counted(self):
        r = self.parse([("sleeps.csv", SLEEPS.replace("2026-11-20 06:35:00", "yesterday"))])
        self.assertEqual(r["counts"]["skipped_bad_date"], 1)
        self.assertEqual(r["days"], {})


class Store(Tmp):
    def setUp(self):
        super().setUp()
        self.store = LiveStore(self.d)
        self.addCleanup(self.store.close)

    def counts(self):
        return (self.store.one("SELECT COUNT(*) n FROM health_daily")["n"],
                self.store.one("SELECT COUNT(*) n FROM workouts")["n"])

    def test_apple_twice_no_duplicates(self):
        r = self.apple(standard_body())
        first = H.apply(self.store, r)
        snap = self.store.rows("SELECT date, sleep_hours, resting_hr, hrv, steps FROM health_daily ORDER BY date")
        H.apply(self.store, self.apple(standard_body()))
        self.assertEqual(self.counts(), (2, 2))
        self.assertEqual(self.store.rows("SELECT date, sleep_hours, resting_hr, hrv, steps FROM health_daily "
                                         "ORDER BY date"), snap)
        self.assertEqual(first["not_stored"], ["sleep_awake_hours", "sleep_deep_hours", "sleep_light_hours",
                                               "sleep_rem_hours"])

    def test_whoop_twice_no_duplicates(self):
        files = [("physiological_cycles.csv", CYCLES), ("sleeps.csv", SLEEPS), ("workouts.csv", WORKOUTS)]
        H.apply(self.store, H.parse_whoop_texts(files))
        H.apply(self.store, H.parse_whoop_texts(files))
        self.assertEqual(self.counts(), (2, 2))

    def test_missing_values_never_overwrite_existing(self):
        self.store.upsert_daily("2026-11-21", source="garmin", sleep_hours=7.1, resting_hr=57)
        H.apply(self.store, self.apple(standard_body()))
        row = self.store.one("SELECT * FROM health_daily WHERE date='2026-11-21'")
        self.assertEqual((row["sleep_hours"], row["resting_hr"], row["steps"]), (7.1, 57, 812))
        self.assertIsNone(row["hrv"])

    def test_stages_passed_when_store_has_them(self):
        seen = {}

        class Wide:
            con = sqlite3.connect(":memory:")  # apply() needs a connection to roll back

            def upsert_daily(self, day, source, **v):
                seen[day] = v

            def add_workout(self, *a):
                pass
        H.apply(Wide(), self.apple(standard_body()), fields=H.STORE_FIELDS + H.STAGE_FIELDS)
        self.assertEqual(seen["2026-11-20"]["sleep_deep_hours"], 1.5)


class Cli(Tmp):
    def run_cli(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = H.main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_apple_preview_and_json(self):
        p = self.zipped(HEAD + standard_body() + TAIL)
        j = os.path.join(self.d, "out.json")
        code, out, _ = self.run_cli(["apple", p, "--json", j])
        self.assertEqual(code, 0)
        self.assertIn("apple-health: 2 days, 2 workouts", out)
        with open(j, encoding="utf-8") as f:
            self.assertIn("2026-11-20", json.load(f)["days"])
        with self.assertRaises(FileExistsError):
            self.run_cli(["apple", p, "--json", j])

    def test_refused_exit_2_and_whoop_files(self):
        bad = self.zipped('<?xml version="1.0"?><Other/>')
        self.assertEqual(self.run_cli(["apple", bad])[0], 2)
        files = []
        for name, text in (("physiological_cycles.csv", CYCLES), ("workouts.csv", WORKOUTS)):
            files.append(os.path.join(self.d, name))
            with open(files[-1], "w", encoding="utf-8") as f:
                f.write(text)
        code, out, _ = self.run_cli(["whoop"] + files)
        self.assertEqual(code, 0)
        self.assertIn("whoop: 2 days, 2 workouts", out)

    def test_missing_file_exit_3(self):
        self.assertEqual(self.run_cli(["whoop", os.path.join(self.d, "none.csv")])[0], 3)


class Hygiene(unittest.TestCase):
    def test_no_network(self):
        d = tempfile.mkdtemp()
        try:
            p = os.path.join(d, "e.zip")
            with zipfile.ZipFile(p, "w") as z:
                z.writestr("export.xml", HEAD + standard_body() + TAIL)
            with mock.patch.object(socket.socket, "connect", side_effect=AssertionError("network")):
                H.parse_apple(p)
                H.parse_whoop_texts([("c.csv", CYCLES)])
        finally:
            shutil.rmtree(d)



# ---------------------------------------------------------------- the way in: preview, confirm, apply
@pytest.fixture
async def app(settings, clock, tmp_path, monkeypatch):  # type: ignore[no-untyped-def]
    uploads = tmp_path / "uploads"
    uploads.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(uploads))  # to see that nothing is left behind
    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    client = TestClient(TestServer(create_app(basil)))
    await client.start_server()
    client.basil, client.uploads = basil, uploads  # type: ignore[attr-defined]
    yield client
    await client.close()
    await basil.stop()


def zipped_export(xml: str) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("apple_health_export/export.xml", xml)
    return out.getvalue()


def tables(client) -> list:  # type: ignore[no-untyped-def]
    return [client.basil.db.query(f"SELECT * FROM {t} ORDER BY 1") for t in ("health_daily", "workouts")]


def stable(client) -> list:  # type: ignore[no-untyped-def]
    return [[{k: v for k, v in row.items() if k not in ("updated_at", "id")} for row in t] for t in tables(client)]


async def preview(client, data: bytes, name: str = "export.zip", **kw):  # type: ignore[no-untyped-def]
    resp = await client.post(f"/api/health/export/preview?name={name}", data=data, **kw)
    return resp.status, await resp.json()


async def confirm(client, found: dict):  # type: ignore[no-untyped-def,type-arg]
    resp = await client.post("/api/health/export/apply", json={"id": found["id"]})
    return resp.status, await resp.json()


async def test_preview_writes_nothing_then_apply_writes_once(app) -> None:  # type: ignore[no-untyped-def]
    before = stable(app)
    status, found = await preview(app, zipped_export(HEAD + standard_body() + TAIL))
    assert status == 200 and (found["days"], found["workouts"]) == (2, 2) and found["notes"]
    assert stable(app) == before and not list(app.uploads.iterdir())
    assert (await confirm(app, found))[0] == 200
    once = stable(app)
    assert once != before and {r["source"] for r in once[0]} == {"apple-health"}  # the samples are gone
    assert (await confirm(app, found))[0] == 409  # one preview, one write
    again = (await preview(app, zipped_export(HEAD + standard_body() + TAIL)))[1]
    assert (await confirm(app, again))[0] == 200
    assert stable(app) == once


async def test_whoop_csv_goes_the_same_way(app) -> None:  # type: ignore[no-untyped-def]
    status, found = await preview(app, WORKOUTS.encode(), "workouts.csv")
    assert status == 200 and found["source"] == "whoop" and found["workouts"] == 2
    assert (await confirm(app, found))[0] == 200


async def test_bad_files_write_nothing_and_leave_no_temp_file(app) -> None:  # type: ignore[no-untyped-def]
    before = stable(app)
    good = zipped_export(HEAD + standard_body() + TAIL)
    for data, name in ((b"not a zip", "export.zip"), (good[: len(good) // 2], "export.zip"),
                       ((HEAD + standard_body()).encode(), "export.xml"), (b"a,b\n1,2\n", "x.csv"),
                       (good, "export.exe"), (zipped_export(HEAD + TAIL), "export.zip")):
        status, out = await preview(app, data, name)
        assert status == 400 and out["error"], name
    assert stable(app) == before and not list(app.uploads.iterdir())


async def test_a_write_that_fails_partway_changes_nothing(app, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    found = (await preview(app, zipped_export(HEAD + standard_body() + TAIL)))[1]
    before = stable(app)

    def boom(*a, **k):  # type: ignore[no-untyped-def]
        raise RuntimeError("disk full")

    monkeypatch.setattr(app.basil.health, "add_workout", boom)  # after the days were written
    assert (await confirm(app, found))[0] == 400
    assert stable(app) == before


async def test_this_pc_only_and_size_limited(app, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    import basil.server as server

    far = {"X-Forwarded-For": "100.64.0.9"}  # came through a proxy: not this PC
    status, _ = await preview(app, b"x", headers=far)
    assert status in (401, 403)
    resp = await app.post("/api/health/export/apply", json={"id": "x"}, headers=far)
    assert resp.status in (401, 403)
    monkeypatch.setattr(server, "MAX_HEALTH_UPLOAD", 100)
    status, out = await preview(app, zipped_export(HEAD + standard_body() + TAIL))
    assert status == 413 and not list(app.uploads.iterdir())
