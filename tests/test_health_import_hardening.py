"""Hardening of the Apple Health and WHOOP import (Duet package 105), against the app's own store. Made-up data."""
import io
import os
import shutil
import sqlite3
import tempfile
import unittest
import zipfile
from unittest import mock

from basil.db import Database
from basil.integrations import health_import as H
from basil.integrations.health import HealthStore
from tests.test_health_import import CYCLES, HEAD, SLEEPS, TAIL, WORKOUTS, night, rec, sleep, standard_body


class LiveLikeStore(HealthStore):
    """The app's store on a throwaway database; fail_after makes the next write after N fail."""

    def __init__(self, fail_after=None):
        super().__init__(Database(":memory:"))
        self.one, self.rows = self.db.one, self.db.query
        self.writes, self.fail_after = 0, fail_after

    def _tick(self):
        self.writes += 1
        if self.fail_after is not None and self.writes > self.fail_after:
            raise sqlite3.OperationalError("disk I/O error (simulated)")

    def upsert_daily(self, day, source="manual", **values):
        self._tick()
        super().upsert_daily(day, source, **values)

    def add_workout(self, *a, **k):
        self._tick()
        super().add_workout(*a, **k)


class Tmp(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d)

    def path(self, name, data):
        p = os.path.join(self.d, name)
        with open(p, "wb") as f:
            f.write(data)
        return p

    def zipped(self, xml, inner="apple_health_export/export.xml", extra=()):
        p = os.path.join(self.d, "export.zip")
        with zipfile.ZipFile(p, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr(inner, xml)
            for n, data in extra:
                z.writestr(n, data)
        return p

    def apple(self, body):
        return H.parse_apple(self.zipped(HEAD + body + TAIL))


class Numbers(unittest.TestCase):
    def test_comma_decimal_is_not_ten_times_bigger(self):
        self.assertEqual(H._num("7,5"), 7.5)            # 104 read this as 75
        self.assertEqual(H._num("1,234"), 1234)          # thousands group
        self.assertEqual(H._num("1,234.5"), 1234.5)
        self.assertEqual(H._num("7,5", ","), 7.5)
        self.assertEqual(H._num("1.234,5", ","), 1234.5)
        self.assertEqual(H._num("1 234"), 1234)
        self.assertEqual(H._num("1 234,5", ","), 1234.5)

    def test_not_a_number_is_none_never_a_guess(self):
        for t in ("12abc", "1,2,3", "nan", "inf", "", "--", "0x1F", "7,5,"):
            self.assertIsNone(H._num(t), t)


class Encodings(Tmp):
    def test_utf8_bom_utf16_and_windows_1252_csv(self):
        text = WORKOUTS.replace("Weightlifting", "Musculación")
        for data in (b"\xef\xbb\xbf" + text.encode(), text.encode("utf-16"), text.encode("cp1252")):
            r = H.parse_whoop([self.path("workouts.csv", data)])
            self.assertEqual([w["kind"] for w in r["workouts"]], ["Running", "Musculación"])

    def test_undecodable_csv_refused_not_replaced(self):
        with self.assertRaises(H.ImportRefused):
            H.parse_whoop([self.path("w.csv", WORKOUTS.encode() + b"\x81\x8d\x90")])

    def test_nul_bytes_refused(self):
        with self.assertRaises(H.ImportRefused):
            H.parse_whoop([self.path("w.csv", b"Workout start time\x00,x\n")])

    def test_utf16_export_xml(self):
        xml = (HEAD + night("2026-11-19", "2026-11-20") + TAIL).replace('encoding="UTF-8"', 'encoding="UTF-16"')
        r = H.parse_apple(self.zipped(xml.encode("utf-16")))
        self.assertEqual(r["days"]["2026-11-20"]["sleep_hours"], 7.5)


class Columns(Tmp):
    def test_semicolon_csv_with_comma_decimals(self):
        semi = CYCLES.replace(",", ";").replace(";432;", ";432,5;")
        r = H.parse_whoop_texts([("cycles.csv", semi)])
        self.assertEqual(r["files"][0]["delimiter"], ";")
        self.assertEqual(r["days"]["2026-11-20"]["sleep_hours"], round(432.5 / 60, 2))

    def test_reordered_columns(self):
        lines = [l.split(",") for l in WORKOUTS.strip().split("\n")]
        flipped = "\n".join(",".join(reversed(l)) for l in lines) + "\n"
        a = H.parse_whoop_texts([("w.csv", WORKOUTS)])["workouts"]
        b = H.parse_whoop_texts([("w.csv", flipped)])["workouts"]
        self.assertEqual(a, b)

    def test_translated_headers_with_a_column_map(self):
        de = SLEEPS.replace("Wake onset", "Aufwachzeit").replace("Asleep duration (min)", "Schlafdauer (min)")
        with self.assertRaises(H.ImportRefused):          # not recognised without the map: refused, not guessed
            H.parse_whoop_texts([("schlaf.csv", de)])
        r = H.parse_whoop_texts([("schlaf.csv", de)], columns={"Aufwachzeit": "Wake onset",
                                                               "Schlafdauer (min)": "Asleep duration (min)"})
        self.assertEqual(r["days"]["2026-11-20"]["sleep_hours"], round(436 / 60, 2))

    def test_missing_columns_named(self):
        thin = "Cycle start time,Wake onset,Resting heart rate (bpm)\n2026-11-19 22:41:00,2026-11-20 06:35:00,54\n"
        r = H.parse_whoop_texts([("c.csv", thin)])
        self.assertEqual(r["files"][0]["missing_columns"], ["hrv"])
        self.assertTrue(any("no column found for hrv" in n for n in r["notes"]))
        self.assertEqual(r["days"], {"2026-11-20": {"resting_hr": 54}})

    def test_column_map_from_command_line_must_be_names(self):
        p = self.path("map.json", b'{"a": 1}')
        c = self.path("s.csv", SLEEPS.encode())
        with mock.patch("sys.stderr", io.StringIO()), mock.patch("sys.stdout", io.StringIO()):
            self.assertEqual(H.main(["whoop", c, "--columns", p]), 2)


class Times(Tmp):
    def test_night_across_daylight_saving_end(self):
        # US clocks fall back at 2:00 on Sun Nov 1, 2026: 23:00 CDT to 06:00 CST is 8 hours, not 7
        body = sleep("AsleepCore", "2026-10-31 23:00:00 -0500", "2026-11-01 06:00:00 -0600")
        self.assertEqual(self.apple(body)["days"]["2026-11-01"]["sleep_hours"], 8.0)

    def test_night_across_daylight_saving_start(self):
        body = sleep("AsleepCore", "2026-03-07 23:00:00 -0600", "2026-03-08 07:00:00 -0500")
        self.assertEqual(self.apple(body)["days"]["2026-03-08"]["sleep_hours"], 7.0)

    def test_whoop_offsets_give_true_length_across_the_change(self):
        w = ("Workout start time,Workout end time,Activity name\n"
             "2026-11-01 01:30:00-0500,2026-11-01 01:10:00-0600,Walking\n")
        self.assertEqual(H.parse_whoop_texts([("w.csv", w)])["workouts"][0]["duration_min"], 40.0)

    def test_naive_end_before_start_is_no_length(self):
        w = "Workout start time,Workout end time,Activity name\n2026-11-01 01:30:00,2026-11-01 01:10:00,Walking\n"
        self.assertIsNone(H.parse_whoop_texts([("w.csv", w)])["workouts"][0]["duration_min"])

    def test_whoop_timezone_column_and_z(self):
        self.assertEqual(H.whoop_tz("UTC-05:00").utcoffset(None).total_seconds(), -18000)
        self.assertEqual(H.whoop_tz("+0530").utcoffset(None).total_seconds(), 19800)
        self.assertIsNone(H.whoop_tz("UTC+25:00"))
        self.assertEqual(H.whoop_time("2026-11-20T06:35:00Z").utcoffset().total_seconds(), 0)


class Naps(Tmp):
    def test_daytime_nap_alone_is_not_the_night(self):
        body = sleep("AsleepCore", "2026-11-22 13:30:00 -0600", "2026-11-22 14:20:00 -0600")
        self.assertEqual(self.apple(body)["days"], {})      # 104 stored this nap as the day's sleep

    def test_late_night_that_starts_after_midnight(self):
        body = sleep("AsleepCore", "2026-11-22 01:10:00 -0600", "2026-11-22 08:40:00 -0600")
        self.assertEqual(self.apple(body)["days"]["2026-11-22"]["sleep_hours"], 7.5)

    def test_night_with_a_long_wake_in_the_middle_is_one_night(self):
        body = sleep("AsleepCore", "2026-11-21 22:00:00 -0600", "2026-11-22 01:00:00 -0600")
        body += sleep("AsleepCore", "2026-11-22 02:30:00 -0600", "2026-11-22 06:30:00 -0600")
        self.assertEqual(self.apple(body)["days"]["2026-11-22"]["sleep_hours"], 7.0)

    def test_short_night_ending_in_the_morning_is_kept(self):
        body = sleep("AsleepCore", "2026-11-22 04:00:00 -0600", "2026-11-22 06:30:00 -0600")
        self.assertEqual(self.apple(body)["days"]["2026-11-22"]["sleep_hours"], 2.5)


class Truncated(Tmp):
    def test_cut_zip_refused(self):
        full = HEAD + "".join(rec(H.STEPS, f"2026-02-01 10:{m:02d}:00 -0600", f"2026-02-01 10:{m:02d}:30 -0600",
                                      m, "count") for m in range(60)) * 200 + TAIL
        p = self.zipped(full)
        with open(p, "rb") as f:
            data = f.read()
        for cut in (len(data) // 2, len(data) - 30):
            with self.subTest(cut=cut):
                with self.assertRaises(H.ImportRefused):
                    H.parse_apple(self.path("cut.zip", data[:cut]))

    def test_damage_anywhere_is_refused_not_crashed(self):
        with open(self.zipped(HEAD + standard_body() + TAIL), "rb") as f:
            data = f.read()
        for at in range(len(data) - 40):
            flipped = data[:at] + bytes([data[at] ^ 0xFF]) + data[at + 1:]
            for bad in (data[:at] + data[at + 40:], flipped):  # 40 bytes gone, or one byte wrong
                try:
                    H.parse_apple(self.path("holed.zip", bad))
                except H.ImportRefused:
                    pass

    def test_corrupt_entry_refused(self):
        p = self.zipped(HEAD + standard_body() * 50 + TAIL)
        data = bytearray(open(p, "rb").read())
        data[200:260] = b"\x00" * 60                      # damage the compressed stream, keep the directory
        with self.assertRaises(H.ImportRefused):
            H.parse_apple(self.path("bad.zip", bytes(data)))

    def test_cut_xml_refused(self):
        p = self.path("export.xml", (HEAD + standard_body()).encode()[:-15])
        with self.assertRaises(H.ImportRefused):
            H.parse_apple(p)

    def test_cut_csv_last_row_left_out_and_said(self):
        cut = WORKOUTS[: WORKOUTS.rindex(",Weightlifting")]
        r = H.parse_whoop_texts([("w.csv", cut)])
        self.assertEqual(len(r["workouts"]), 1)
        self.assertTrue(any("cut short" in n for n in r["notes"]))

    def test_row_with_extra_cells_left_out(self):
        r = H.parse_whoop_texts([("w.csv", WORKOUTS.replace(",151\n", ",151,9,9\n"))])
        self.assertEqual(len(r["workouts"]), 1)


class Attacks(Tmp):
    def test_parameter_entity_refused(self):
        xml = ('<?xml version="1.0"?>\n<!DOCTYPE HealthData [<!ENTITY % p "<!ENTITY a \'x\'>"> %p;]>\n'
               '<HealthData/>\n')
        with self.assertRaises(H.ImportRefused):
            H.parse_apple(self.zipped(xml))

    def test_total_unpacked_limit(self):
        with mock.patch.object(H, "MAX_TOTAL_UNPACKED", 1000):
            with self.assertRaises(H.ImportRefused) as cm:
                H.parse_apple(self.zipped(HEAD + TAIL, extra=[("a.bin", "x" * 2000)]))
        self.assertIn("total limit", str(cm.exception))

    def test_entry_bigger_than_header_says(self):
        p = self.zipped(HEAD + standard_body() + TAIL)
        real = H.safe_zip

        def lying(path, want=None):
            z = real(path, want)
            for i in z.infolist():
                i.file_size -= 100        # the header claims less than the entry really holds
            return z
        with mock.patch.object(H, "safe_zip", lying):
            with self.assertRaises(H.ImportRefused):
                H.parse_apple(p)

    def test_out_of_range_values_dropped_and_counted(self):
        body = rec(H.RHR, "2026-11-20 05:00:00 -0600", "2026-11-20 05:00:00 -0600", 0, "count/min")
        body += rec(H.HRV, "2026-11-20 03:00:00 -0600", "2026-11-20 03:01:00 -0600", 9999, "ms")
        r = self.apple(body)
        self.assertEqual(r["days"], {"2026-11-20": {}} if "2026-11-20" in r["days"] else {})
        self.assertEqual(r["counts"]["out_of_range"], 2)


class Duplicates(Tmp):
    def test_repeated_samples_and_workouts_count_once(self):
        b = standard_body()
        r = self.apple(b + rec(H.RHR, "2026-11-20 05:00:00 -0600", "2026-11-20 05:00:00 -0600", 54, "count/min")
                       + night("2026-11-19", "2026-11-20"))
        self.assertEqual(r["days"]["2026-11-20"]["resting_hr"], 55)
        self.assertEqual(r["days"]["2026-11-20"]["sleep_hours"], 7.5)
        r2 = H.parse_whoop_texts([("w.csv", WORKOUTS), ("w2.csv", WORKOUTS)])
        self.assertEqual(len(r2["workouts"]), 2)
        self.assertEqual(r2["counts"]["duplicates"], 2)


class Writes(Tmp):
    def counts(self, s):
        return (s.one("SELECT COUNT(*) n FROM health_daily")["n"], s.one("SELECT COUNT(*) n FROM workouts")["n"])

    def test_twice_into_an_autocommit_store_adds_nothing(self):
        s = LiveLikeStore()
        r = self.apple(standard_body())
        H.apply(s, r)
        before = (self.counts(s), s.rows("SELECT date, sleep_hours, steps, resting_hr, hrv FROM health_daily"))
        H.apply(s, self.apple(standard_body()))
        self.assertEqual((self.counts(s), s.rows("SELECT date, sleep_hours, steps, resting_hr, hrv FROM health_daily")),
                         before)
        H.apply(s, H.parse_whoop_texts([("w.csv", WORKOUTS)]))
        after_one = self.counts(s)
        H.apply(s, H.parse_whoop_texts([("w.csv", WORKOUTS)]))
        self.assertEqual(self.counts(s), after_one)

    def test_failure_part_way_leaves_nothing(self):
        r = self.apple(standard_body())
        for n in (0, 1, 2, 3):
            with self.subTest(fail_after=n):
                s = LiveLikeStore(fail_after=n)
                with self.assertRaises(Exception):
                    H.apply(s, r)
                self.assertEqual(self.counts(s), (0, 0))   # 104 left the first n writes behind

    def test_failure_keeps_what_was_there_before(self):
        s = LiveLikeStore()
        s.upsert_daily("2026-11-20", source="garmin", steps=1)
        s.fail_after = s.writes + 2
        with self.assertRaises(Exception):
            H.apply(s, self.apple(standard_body()))
        self.assertEqual(s.one("SELECT steps, source FROM health_daily WHERE date='2026-11-20'"),
                         {"steps": 1, "source": "garmin"})

    def test_bad_result_refused_before_any_write(self):
        good = self.apple(standard_body())
        for bad in ({**good, "days": {**good["days"], "2026-13-40": {"steps": 5}}},
                    {**good, "days": {**good["days"], "2026-11-22": {"steps": -5}}},
                    {**good, "days": {**good["days"], "2026-11-22": {"steps": "5"}}},
                    {**good, "workouts": good["workouts"] + [{"date": "x", "kind": "Run", "start": "1"}]},
                    {**good, "source": "elsewhere"}):
            s = LiveLikeStore()
            with self.assertRaises((H.ImportRefused, ValueError)):
                H.apply(s, bad)
            self.assertEqual(s.writes, 0)

    def test_store_without_a_connection_refused(self):
        class Bare:
            def upsert_daily(self, *a, **k):
                raise AssertionError("written")
        with self.assertRaises(H.ImportRefused):
            H.apply(Bare(), self.apple(standard_body()))
