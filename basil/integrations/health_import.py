"""Import Apple Health and WHOOP exports into the assistant's daily health record.

    python -m basil.integrations.health_import apple export.zip [--since 2026-01-01] [--json out.json]
    python -m basil.integrations.health_import whoop my_whoop_data.zip   (or the CSV files) [--json out.json]
        [--columns my_columns.json]   # your own header names, for a translated or renamed export

Reads files the user exported. Never signs in anywhere and never uses the network. The command line only shows
what it found (and can write it as JSON); `apply()` writes it into the app's health store through the store's own
`upsert_daily` and `add_workout`, so importing the same file twice updates the same rows instead of adding new ones.

One daily record per date, the date being the local day the person woke up (the same day Garmin gives a night).
A value the export doesn't have stays missing; it is never filled with 0. Standard library only.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import lzma
import os
import re
import stat
import sys
import zipfile
import zlib
from datetime import date, datetime, timedelta, timezone
from xml.parsers import expat

# Fields the health store keeps (DAILY_FIELDS in integrations/health.py).
STORE_FIELDS = ("sleep_hours", "sleep_score", "resting_hr", "hrv", "steps", "body_battery", "stress")
# Sleep stages the health store has no columns for yet.
STAGE_FIELDS = ("sleep_deep_hours", "sleep_rem_hours", "sleep_light_hours", "sleep_awake_hours")
DAILY_KEYS = ("sleep_hours", "sleep_score", "resting_hr", "hrv", "steps") + STAGE_FIELDS

MAX_ZIP_ENTRIES = 100000
MAX_XML_BYTES = 16 * 1024 ** 3     # 16 GB unpacked; exports of many years run to a few GB
MAX_RATIO = 200                    # unpacked / packed; real export.xml compresses about 10 to 30 times
MAX_CSV_BYTES = 512 * 1024 ** 2    # one CSV, and all the CSVs of one import together
MAX_TOTAL_UNPACKED = 20 * 1024 ** 3   # all entries of one zip together
NAP_MAX_HOURS = 3.0                # a daytime session this short is a nap, never the night
NAP_WAKE_HOURS = range(10, 21)     # ...when it ends between 10:00 and 20:59 local time
# Values outside these are dropped and counted, never stored.
RANGES = {"sleep_hours": (0, 20), "sleep_score": (0, 100), "resting_hr": (20, 220), "hrv": (1, 400),
          "steps": (0, 200000), "sleep_deep_hours": (0, 20), "sleep_rem_hours": (0, 20),
          "sleep_light_hours": (0, 20), "sleep_awake_hours": (0, 20)}
WORKOUT_RANGES = {"avg_hr": (20, 250), "calories": (0, 20000)}  # a workout's own numbers (D15-8)
CHUNK = 1 << 20
NAP_GAP = timedelta(hours=2)       # sleep samples further apart than this are separate sessions


# what reading one damaged entry can raise (OSError: a bad offset or bzip2 data)
DAMAGED_ENTRY = (zipfile.BadZipFile, OSError, EOFError, zlib.error, lzma.LZMAError, NotImplementedError, RuntimeError)


class ImportRefused(Exception):
    """The file is unsafe or not the expected export. Nothing was imported."""


# ---------------------------------------------------------------- shared helpers

_THOUSANDS_DOT = re.compile(r"^-?\d{1,3}(,\d{3})+(\.\d+)?$")
_THOUSANDS_COMMA = re.compile(r"^-?\d{1,3}(\.\d{3})+(,\d+)?$")


def _num(text, decimal="."):
    """'7.5' -> 7.5. decimal is the file's decimal mark: '.' or ','.

    With '.', '1,234' is a thousands group (1234) and '7,5' a comma decimal (7.5): thousands groups always have
    three digits. With ',', '7,5' is 7.5 and '1.234,5' is 1234.5. Spaces and no-break spaces between digit groups
    are dropped. Anything else that isn't a plain number is None, never a guess."""
    if text is None:
        return None
    t = str(text).strip().replace("\u00a0", "").replace("\u202f", "").replace(" ", "")
    if t in ("", "-", "--", "n/a", "N/A", "null", "None"):
        return None
    if decimal == ",":
        if _THOUSANDS_COMMA.match(t):
            t = t.replace(".", "")
        t = t.replace(",", ".") if t.count(",") == 1 and "." not in t else t
    elif "," in t:
        if _THOUSANDS_DOT.match(t):
            t = t.replace(",", "")
        elif re.fullmatch(r"-?\d+,\d{1,2}|-?\d+,\d{4,}", t):
            t = t.replace(",", ".")
        else:
            return None
    if not re.fullmatch(r"-?(\d+(\.\d*)?|\.\d+)([eE][-+]?\d+)?", t):
        return None
    try:
        v = float(t)
    except ValueError:
        return None
    return v if v == v and abs(v) != float("inf") else None


def _r(v, nd=2):
    return None if v is None else round(v, nd)


def _new_day():
    return {k: None for k in DAILY_KEYS}


def _clean(day):
    return {k: v for k, v in day.items() if v is not None}


def _in_range(field, v, counts):
    lo, hi = RANGES.get(field, (None, None))
    if v is None or lo is None or lo <= v <= hi:
        return v
    counts["out_of_range"] = counts.get("out_of_range", 0) + 1
    return None


def decode_text(data, name="file"):
    """bytes -> (text, encoding). Byte order marks first (UTF-8, UTF-16), then strict UTF-8, then Windows-1252.
    Never replaces characters silently; a file that is none of these is refused."""
    if b"\0" in data[:4096] and not data.startswith((b"\xff\xfe", b"\xfe\xff")):
        raise ImportRefused(f"{name} has NUL bytes; it is not a text CSV")
    for bom, enc in ((b"\xef\xbb\xbf", "utf-8-sig"), (b"\xff\xfe", "utf-16"), (b"\xfe\xff", "utf-16")):
        if data.startswith(bom):
            try:
                return data.decode(enc), enc
            except UnicodeDecodeError:
                raise ImportRefused(f"{name} starts with a {enc} mark but isn't valid {enc}")
    try:
        return data.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        pass
    try:
        return data.decode("cp1252"), "cp1252"
    except UnicodeDecodeError:
        raise ImportRefused(f"{name} is not UTF-8, UTF-16 or Windows-1252 text")


def sniff_csv(text):
    """-> (delimiter, decimal mark). Counts separators in the header line outside quotes."""
    first = text.lstrip("\ufeff").split("\n", 1)[0]
    plain = re.sub(r'"[^"]*"', "", first)
    counts = {d: plain.count(d) for d in (",", ";", "\t")}
    delim = max(counts, key=lambda d: (counts[d], d == ","))
    if counts[delim] == 0:
        delim = ","
    return delim, ("," if delim == ";" else ".")


def safe_zip(path, want=None):
    """Open a zip and check every entry before anything is read. Returns the open ZipFile.

    Refuses absolute paths, drive letters, backslashes, '..', links, too many entries and unpacked sizes or
    ratios that look like a zip bomb. Entries are only ever streamed, never written to disk."""
    try:
        z = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError, NotImplementedError) as e:  # the last: a damaged "version needed" byte
        raise ImportRefused(f"not a readable zip file: {e}")
    infos = z.infolist()
    if len(infos) > MAX_ZIP_ENTRIES:
        z.close()
        raise ImportRefused(f"zip has more than {MAX_ZIP_ENTRIES} entries")
    if sum(i.file_size for i in infos) > MAX_TOTAL_UNPACKED:
        z.close()
        raise ImportRefused("the zip would unpack to more than the total limit; looks like a zip bomb")
    for i in infos:
        n = i.filename
        parts = n.rstrip("/").split("/")
        bad = ("\\" in n or n.startswith("/") or (len(n) > 1 and n[1] == ":") or "\0" in n
               or any(p in ("..", ".") for p in parts))
        if bad:
            z.close()
            raise ImportRefused(f"unsafe path in zip: {n!r}")
        if stat.S_ISLNK((i.external_attr >> 16) & 0xFFFF):
            z.close()
            raise ImportRefused(f"link in zip: {n!r}")
        limit = MAX_XML_BYTES if n.lower().endswith(".xml") else MAX_CSV_BYTES
        if i.file_size > limit:
            z.close()
            raise ImportRefused(f"{n!r} would unpack to {i.file_size} bytes, over the limit")
        if i.compress_size and i.file_size / i.compress_size > MAX_RATIO and i.file_size > 10 * 1024 ** 2:
            z.close()
            raise ImportRefused(f"{n!r} unpacks {i.file_size // i.compress_size} times larger; looks like a zip bomb")
    return z


class _Capped(io.RawIOBase):
    """Stops reading past the size the zip promised, in case the header lies."""

    def __init__(self, f, cap):
        self.f, self.left = f, cap

    def readable(self):
        return True

    def readinto(self, b):
        data = self.f.read(min(len(b), self.left + 1))
        if len(data) > self.left:
            raise ImportRefused("entry is larger than the zip says")
        self.left -= len(data)
        b[:len(data)] = data
        return len(data)


# ---------------------------------------------------------------- Apple Health

APPLE_DATE = re.compile(r"^(\d{4}-\d{2}-\d{2}) (\d{2}):(\d{2}):(\d{2}) ([+-])(\d{2})(\d{2})$")
SLEEP = "HKCategoryTypeIdentifierSleepAnalysis"
STEPS = "HKQuantityTypeIdentifierStepCount"
RHR = "HKQuantityTypeIdentifierRestingHeartRate"
HRV = "HKQuantityTypeIdentifierHeartRateVariabilitySDNN"
SLEEP_STAGE = {
    "HKCategoryValueSleepAnalysisAsleepCore": "light",
    "HKCategoryValueSleepAnalysisAsleepDeep": "deep",
    "HKCategoryValueSleepAnalysisAsleepREM": "rem",
    "HKCategoryValueSleepAnalysisAsleepUnspecified": "asleep",
    "HKCategoryValueSleepAnalysisAsleep": "asleep",  # deprecated name, still in older exports
    "HKCategoryValueSleepAnalysisAwake": "awake",
    "HKCategoryValueSleepAnalysisInBed": "inbed",
}
ASLEEP = ("light", "deep", "rem", "asleep")


def _sane_workout(w, counts):
    """A heart rate or calorie count no workout can have is left out, like an impossible length (-1 kcal was saved)."""
    for k, (lo, hi) in WORKOUT_RANGES.items():
        if w.get(k) is not None and not lo <= w[k] <= hi:
            w[k] = None
            counts["out_of_range"] = counts.get("out_of_range", 0) + 1
    return w


def apple_time(text):
    """'2026-11-20 06:45:00 -0600' -> aware datetime, or None."""
    m = APPLE_DATE.match((text or "").strip())
    if not m:
        return None
    d, hh, mm, ss, sign, oh, om = m.groups()
    off = timedelta(hours=int(oh), minutes=int(om)) * (1 if sign == "+" else -1)
    try:
        return datetime.fromisoformat(f"{d}T{hh}:{mm}:{ss}").replace(tzinfo=timezone(off))
    except ValueError:
        return None


def _kind(activity):
    name = re.sub(r"^HKWorkoutActivityType", "", activity or "") or "Workout"
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name)


def _minutes(value, unit):
    v = _num(value)
    if v is None:
        return None
    u = (unit or "min").lower()
    return v / 60 if u in ("s", "sec") else v * 60 if u in ("hr", "h") else v


def _kcal(value, unit):
    v = _num(value)
    if v is None:
        return None
    return v / 4.184 if (unit or "kcal").lower() == "kj" else v


class _AppleReader:
    def __init__(self, since=None):
        self.since = since
        self.steps = {}          # day -> source -> total
        self.rhr = {}            # day -> [values]
        self.hrv = {}            # day -> [(time, value)]
        self.sleep = {}          # source -> [(start, end, stage)]
        self.workouts = []
        self.counts = {"records": 0, "used": 0, "workouts": 0, "skipped_bad_date": 0, "skipped_unit": 0,
                       "duplicates": 0}
        self._seen = set()       # exact repeats of a sample (same type, source, times, value) count once
        self.root_seen = False
        self._workout = None

    def keep(self, when):
        return when is not None and (self.since is None or when.date() >= self.since)

    def start(self, tag, a):
        if not self.root_seen:
            if tag != "HealthData":
                raise ImportRefused(f"not an Apple Health export (root element is {tag!r})")
            self.root_seen = True
            return
        if tag == "Record":
            self.counts["records"] += 1
            self.record(a)
        elif tag == "Workout":
            self._workout = dict(a, _stats={})
        elif tag == "WorkoutStatistics" and self._workout is not None:
            self._workout["_stats"][a.get("type", "")] = a

    def end(self, tag):
        if tag == "Workout" and self._workout is not None:
            self.workout(self._workout)
            self._workout = None

    def record(self, a):
        t = a.get("type")
        if t not in (SLEEP, STEPS, RHR, HRV):
            return
        start, end = apple_time(a.get("startDate")), apple_time(a.get("endDate"))
        if start is None or end is None or end < start:
            self.counts["skipped_bad_date"] += 1
            return
        # Exact repeats of a sleep, heart rate or HRV sample count once (a few a day, so the set stays small).
        # Steps are not checked: years of step samples would fill memory, and the per-source total is taken as given.
        if t != STEPS:
            key = hash((t, a.get("sourceName"), a.get("startDate"), a.get("endDate"), a.get("value"), a.get("unit")))
            if key in self._seen:
                self.counts["duplicates"] += 1
                return
            self._seen.add(key)
        if t == SLEEP:
            stage = SLEEP_STAGE.get(a.get("value", ""))
            if stage and self.keep(end):
                self.sleep.setdefault(a.get("sourceName", "?"), []).append((start, end, stage))
                self.counts["used"] += 1
            return
        if not self.keep(start):
            return
        v, unit = _num(a.get("value")), (a.get("unit") or "")
        if v is None:
            return
        day = start.date().isoformat()
        if t == STEPS:
            if unit not in ("count", ""):
                self.counts["skipped_unit"] += 1
                return
            src = self.steps.setdefault(day, {})
            src[a.get("sourceName", "?")] = src.get(a.get("sourceName", "?"), 0) + v
        elif t == RHR:
            if unit not in ("count/min", ""):
                self.counts["skipped_unit"] += 1
                return
            self.rhr.setdefault(day, []).append(v)
        elif t == HRV:
            if unit not in ("ms", ""):
                self.counts["skipped_unit"] += 1
                return
            self.hrv.setdefault(day, []).append((start, v))
        self.counts["used"] += 1

    def workout(self, a):
        start, end = apple_time(a.get("startDate")), apple_time(a.get("endDate"))
        if start is None or not self.keep(start):
            if start is None:
                self.counts["skipped_bad_date"] += 1
            return
        stats = a["_stats"]
        dur = _minutes(a.get("duration"), a.get("durationUnit"))
        if dur is None and end is not None:
            dur = (end - start).total_seconds() / 60
        if dur is not None and not 0 <= dur <= 24 * 60:
            dur = None
        kcal = _kcal(a.get("totalEnergyBurned"), a.get("totalEnergyBurnedUnit"))
        if kcal is None:
            s = stats.get("HKQuantityTypeIdentifierActiveEnergyBurned") or {}
            kcal = _kcal(s.get("sum"), s.get("unit"))
        hr = stats.get("HKQuantityTypeIdentifierHeartRate") or {}
        avg_hr = _num(hr.get("average")) if (hr.get("unit") or "count/min") == "count/min" else None
        w = {"date": start.date().isoformat(), "start": start.strftime("%H:%M"),
             "kind": _kind(a.get("workoutActivityType")), "duration_min": _r(dur, 1),
             "avg_hr": _r(avg_hr, 0), "calories": _r(kcal, 0)}
        _sane_workout(w, self.counts)
        key = (w["date"], w["start"], w["kind"])
        if key in self._seen:
            self.counts["duplicates"] += 1
            return
        self._seen.add(key)
        self.workouts.append(w)
        self.counts["workouts"] += 1


def _union_hours(spans):
    total, cur_s, cur_e = timedelta(), None, None
    for s, e in sorted(spans):
        if cur_e is None or s > cur_e:
            if cur_e is not None:
                total += cur_e - cur_s
            cur_s, cur_e = s, e
        else:
            cur_e = max(cur_e, e)
    if cur_e is not None:
        total += cur_e - cur_s
    return total.total_seconds() / 3600


def _sessions(samples):
    """Split one source's sleep samples into sessions separated by NAP_GAP."""
    out, cur, last_end = [], [], None
    for s in sorted(samples):
        if cur and s[0] - last_end > NAP_GAP:
            out.append(cur)
            cur, last_end = [], None
        cur.append(s)
        last_end = s[1] if last_end is None else max(last_end, s[1])
    if cur:
        out.append(cur)
    return out


def apple_nights(sleep_by_source, notes):
    """-> {wake day: stage hours}. One main session per night; the source with stage detail wins over one without,
    then the one with more sleep. Sources are never added together (the phone and the watch both record a night)."""
    best = {}
    naps = 0
    for src, samples in sleep_by_source.items():
        per_day = {}
        for sess in _sessions(samples):
            asleep = [(s, e) for s, e, st in sess if st in ASLEEP]
            if not asleep:
                continue
            wake = max(e for _, e in asleep)
            hours = _union_hours(asleep)
            day = wake.date().isoformat()
            if hours < NAP_MAX_HOURS and wake.hour in NAP_WAKE_HOURS:
                naps += 1          # a short daytime sleep is a nap, never the night, even with no night that day
                continue
            if day in per_day:
                if hours > per_day[day][0]:
                    naps += 1
                    per_day[day] = (hours, sess)
                else:
                    naps += 1
            else:
                per_day[day] = (hours, sess)
        for day, (hours, sess) in per_day.items():
            stages = {k: _union_hours([(s, e) for s, e, st in sess if st == k]) for k in ("light", "deep", "rem", "awake")}
            detailed = any(stages[k] for k in ("light", "deep", "rem"))
            rank = (detailed, hours)
            if day not in best or rank > best[day][0]:
                best[day] = (rank, src, hours, stages, detailed)
    if naps:
        notes.append(f"{naps} naps or shorter extra sleep sessions were left out; each day keeps its main sleep")
    out, sources = {}, set()
    for day, (_, src, hours, stages, detailed) in best.items():
        sources.add(src)
        rec = {"sleep_hours": _r(hours)}
        if detailed:
            rec.update(sleep_light_hours=_r(stages["light"]), sleep_deep_hours=_r(stages["deep"]),
                       sleep_rem_hours=_r(stages["rem"]), sleep_awake_hours=_r(stages["awake"]))
        out[day] = rec
    if len(sleep_by_source) > 1:
        notes.append("sleep was recorded by more than one source; each night uses one source, never their sum")
    return out


def _guard_doctype(parser):
    def no_entities(*a):
        raise ImportRefused("the XML declares entities; Apple Health exports never do, so it was refused")

    def no_external(*a):
        raise ImportRefused("the XML points to an outside file or address; refused")

    parser.EntityDeclHandler = no_entities
    parser.UnparsedEntityDeclHandler = no_entities
    parser.ExternalEntityRefHandler = no_external
    parser.SetParamEntityParsing(expat.XML_PARAM_ENTITY_PARSING_NEVER)

    def doctype(name, sysid, pubid, has_internal):
        if sysid or pubid:
            no_external()
    parser.StartDoctypeDeclHandler = doctype


def parse_apple_stream(stream, since=None):
    """Stream export.xml with expat, never holding the tree. -> result dict."""
    r = _AppleReader(since)
    p = expat.ParserCreate()
    _guard_doctype(p)
    p.StartElementHandler = r.start
    p.EndElementHandler = r.end
    p.buffer_text = True
    try:
        while True:
            chunk = stream.read(CHUNK)
            if not chunk:
                break
            p.Parse(chunk, False)
        p.Parse(b"", True)
    except expat.ExpatError as e:
        raise ImportRefused(f"export.xml is not valid XML ({e})")
    if not r.root_seen:
        raise ImportRefused("no Apple Health data found")
    notes = ["Apple's HRV is SDNN; Garmin and WHOOP report RMSSD. The numbers are not comparable across sources."]
    days = {}

    def day(d):
        return days.setdefault(d, _new_day())
    for d, by_src in r.steps.items():
        day(d)["steps"] = int(round(max(by_src.values())))
        if len(by_src) > 1:
            notes.append(f"{d}: steps from {len(by_src)} sources; the largest single source was used, not their sum")
    for d, vals in r.rhr.items():
        day(d)["resting_hr"] = _r(sum(vals) / len(vals), 0)
    nights = apple_nights(r.sleep, notes)
    for d, rec in nights.items():
        day(d).update(rec)
    for d, vals in r.hrv.items():
        day(d)["hrv"] = _r(sum(v for _, v in vals) / len(vals), 0)
    for rec in days.values():
        for k in list(rec):
            rec[k] = _in_range(k, rec[k], r.counts)
    if r.counts["duplicates"]:
        notes.append(f"{r.counts['duplicates']} repeated samples or workouts in the export were counted once")
    collapsed = [n for n in notes if not re.match(r"^\d{4}-", n)]
    multi = len(notes) - len(collapsed)
    if multi:
        collapsed.append(f"steps came from more than one source on {multi} days; the largest single source was used")
    return {"source": "apple-health", "days": {d: _clean(v) for d, v in sorted(days.items())},
            "workouts": r.workouts, "counts": r.counts, "notes": collapsed}


def parse_apple(path, since=None):
    """Read an Apple Health export zip (or a bare export.xml)."""
    if path.lower().endswith(".xml"):
        with open(path, "rb") as f:
            return parse_apple_stream(f, since)
    with safe_zip(path) as z:
        names = [i for i in z.infolist() if i.filename.rsplit("/", 1)[-1] == "export.xml"]
        if not names:
            raise ImportRefused("no export.xml in the zip; export from the Health app (profile, Export All Health Data)")
        if len(names) > 1:
            raise ImportRefused("more than one export.xml in the zip")
        info = names[0]
        try:
            with z.open(info) as raw:
                return parse_apple_stream(io.BufferedReader(_Capped(raw, info.file_size), CHUNK), since)
        except DAMAGED_ENTRY as e:
            raise ImportRefused(f"the zip is damaged or cut short ({e}); nothing was imported")


# ---------------------------------------------------------------- WHOOP

def _hkey(h):
    """'Deep (SWS) duration (min)' -> 'deep sws duration'; units and % dropped."""
    h = h.strip().lstrip("﻿").lower()
    h = re.sub(r"\((min|ms|bpm|cal|kcal|kj|rpm|celsius|%|s)\)", "", h)
    h = h.replace("%", "").replace("(", "").replace(")", "")
    return re.sub(r"\s+", " ", h).strip()


WHOOP_COLS = {
    "cycle start time": "cycle_start", "cycle timezone": "tz", "sleep onset": "onset", "wake onset": "wake",
    "resting heart rate": "rhr", "heart rate variability": "hrv",
    "sleep performance": "score", "asleep duration": "asleep", "light sleep duration": "light",
    "deep sws duration": "deep", "rem duration": "rem", "awake duration": "awake", "nap": "nap",
    "workout start time": "w_start", "workout end time": "w_end", "duration": "w_dur", "activity name": "w_kind",
    "energy burned": "kcal", "average hr": "avg_hr",
}
# What each kind of file needs to be useful; anything missing is named in the preview.
WHOOP_EXPECT = {"cycles": ("wake", "rhr", "hrv"), "sleeps": ("wake", "asleep"), "workouts": ("w_start", "w_kind")}
WHOOP_DATE_FORMATS = ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M:%S", "%m/%d/%Y %H:%M", "%m/%d/%Y %H:%M:%S",
                      "%Y-%m-%d %H:%M:%S%z", "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%S.%f%z")
_TZ = re.compile(r"^(?:UTC|GMT)?\s*([+-])(\d{1,2}):?(\d{2})?$")


def whoop_tz(text):
    """'UTC-05:00' or '-0500' -> timezone, or None."""
    m = _TZ.match((text or "").strip())
    if not m:
        return None
    sign, hh, mm = m.groups()
    off = timedelta(hours=int(hh), minutes=int(mm or 0))
    return timezone(off if sign == "+" else -off) if off <= timedelta(hours=14) else None


def whoop_time(text, tz=None):
    """Local wall time as written. Aware when the text has an offset or the row has a time zone column."""
    t = (text or "").strip()
    if t.endswith("Z"):
        t = t[:-1] + "+0000"
    for fmt in WHOOP_DATE_FORMATS:
        try:
            v = datetime.strptime(t, fmt)
        except ValueError:
            continue
        return v.replace(tzinfo=tz) if v.tzinfo is None and tz is not None else v
    return None


def _whoop_kind(cols):
    if "w_start" in cols:
        return "workouts"
    if "wake" in cols and ("rhr" in cols or "hrv" in cols):
        return "cycles"
    if "wake" in cols and "asleep" in cols:
        return "sleeps"
    return None


def _whoop_rows(text, name, report, columns=None):
    """-> (kind, rows, decimal). Rows that are cut short or have extra cells are counted and left out."""
    delim, decimal = sniff_csv(text)
    columns = {_hkey(k): v for k, v in (columns or {}).items()}
    short, missing_sentinel = 0, object()
    reader = csv.DictReader(io.StringIO(text.lstrip("﻿"), newline=""), delimiter=delim,
                            restval=missing_sentinel, restkey="_extra")
    heads = reader.fieldnames or []
    cols = {}
    for h in heads:
        key = _hkey(columns.get(_hkey(h), h))
        k = WHOOP_COLS.get(key)
        if k and k not in cols:
            cols[k] = h
    kind = _whoop_kind(cols)
    info = {"name": name, "kind": kind or "not recognised", "delimiter": delim, "decimal": decimal,
            "unused_columns": sorted(h for h in heads if h not in cols.values()),
            "missing_columns": sorted(k for k in WHOOP_EXPECT.get(kind, ()) if k not in cols)}
    report["files"].append(info)
    if kind is None:
        return None, [], decimal
    rows = []
    try:
        for row in reader:
            if "_extra" in row or any(v is missing_sentinel for v in row.values()):
                short += 1
                continue
            rows.append({k: row.get(h) for k, h in cols.items()})
    except csv.Error as e:
        raise ImportRefused(f"{name} is not a readable CSV ({e})")
    if short:
        info["rows_left_out"] = short
        ends_cut = not text.endswith(("\n", "\r"))
        report["notes"].append(f"{name}: {short} rows with missing or extra cells were left out"
                               + (" (the file looks cut short)" if ends_cut else ""))
    return kind, rows, decimal


def parse_whoop_texts(named_texts, columns=None):
    """named_texts: [(file name, csv text)]. columns: optional {their header: WHOOP's header}. -> result dict."""
    report = {"files": [], "notes": []}
    days, workouts = {}, []
    counts = {"rows": 0, "naps_skipped": 0, "skipped_bad_date": 0, "workouts": 0, "duplicates": 0}
    seen_kind, seen_w = set(), set()

    def day(d):
        return days.setdefault(d, _new_day())

    def put(rec, field, v, overwrite):
        v = _in_range(field, v, counts)
        if v is not None and (overwrite or rec[field] is None):
            rec[field] = v

    def sleep_fill(rec, row, dec, overwrite):
        for src, dst in (("asleep", "sleep_hours"), ("light", "sleep_light_hours"), ("deep", "sleep_deep_hours"),
                         ("rem", "sleep_rem_hours"), ("awake", "sleep_awake_hours")):
            v = _num(row.get(src), dec)
            put(rec, dst, None if v is None else _r(v / 60), overwrite)
        put(rec, "sleep_score", _r(_num(row.get("score"), dec), 0), overwrite)

    ordered = []
    for name, text in named_texts:
        kind, rows, dec = _whoop_rows(text, name, report, columns)
        if kind:
            ordered.append((kind, rows, dec))
            seen_kind.add(kind)
    # cycles first, then sleeps (more detailed sleep wins), then workouts
    ordered.sort(key=lambda kr: ("cycles", "sleeps", "workouts").index(kr[0]))
    for kind, rows, dec in ordered:
        for row in rows:
            counts["rows"] += 1
            tz = whoop_tz(row.get("tz"))
            if kind == "workouts":
                st = whoop_time(row.get("w_start"), tz)
                if st is None:
                    counts["skipped_bad_date"] += 1
                    continue
                dur = _num(row.get("w_dur"), dec)
                en = whoop_time(row.get("w_end"), tz)
                if dur is None and en is not None and (en.tzinfo is None) == (st.tzinfo is None):
                    dur = (en.astimezone(timezone.utc) - st.astimezone(timezone.utc)).total_seconds() / 60 \
                        if st.tzinfo else (en - st).total_seconds() / 60
                if dur is not None and not 0 <= dur <= 24 * 60:
                    counts["out_of_range"] = counts.get("out_of_range", 0) + 1
                    dur = None          # an end before the start (a clock change with no offset) is not a length
                w = {"date": st.date().isoformat(), "start": st.strftime("%H:%M"),
                     "kind": (row.get("w_kind") or "Workout").strip() or "Workout",
                     "duration_min": _r(dur, 1), "avg_hr": _r(_num(row.get("avg_hr"), dec), 0),
                     "calories": _r(_num(row.get("kcal"), dec), 0)}
                _sane_workout(w, counts)
                key = (w["date"], w["start"], w["kind"])
                if key in seen_w:
                    counts["duplicates"] += 1
                    continue
                seen_w.add(key)
                workouts.append(w)
                counts["workouts"] += 1
                continue
            if str(row.get("nap") or "").strip().lower() in ("true", "yes", "1"):
                counts["naps_skipped"] += 1
                continue
            wake = whoop_time(row.get("wake"), tz)
            if wake is None:
                if kind == "cycles" and whoop_time(row.get("cycle_start"), tz) is not None:
                    continue  # a cycle with no sleep yet (the current day); nothing to attribute
                counts["skipped_bad_date"] += 1
                continue
            rec = day(wake.date().isoformat())   # the wake day in the person's own local time
            if kind == "cycles":
                put(rec, "resting_hr", _r(_num(row.get("rhr"), dec), 0), True)
                put(rec, "hrv", _r(_num(row.get("hrv"), dec), 0), True)
                sleep_fill(rec, row, dec, overwrite=False)
            else:
                sleep_fill(rec, row, dec, overwrite=True)
    if not seen_kind:
        raise ImportRefused("no WHOOP export file recognised; expected the cycles, sleeps or workouts CSV")
    notes = report["notes"]
    notes.append("WHOOP exports have no step count, so steps stay missing.")
    notes.append("Sleep score is WHOOP's sleep performance %, which is not the same scale as Garmin's sleep score.")
    for f in report["files"]:
        if f.get("missing_columns"):
            notes.append(f"{f['name']}: no column found for {', '.join(f['missing_columns'])}; those stay missing")
    if counts.get("out_of_range"):
        notes.append(f"{counts['out_of_range']} values outside a possible range were left out")
    return {"source": "whoop", "days": {d: _clean(v) for d, v in sorted(days.items()) if _clean(v)},
            "workouts": workouts, "counts": counts, "notes": notes, "files": report["files"]}


def _read_capped(f, name):
    data = f.read(MAX_CSV_BYTES + 1)
    if len(data) > MAX_CSV_BYTES:
        raise ImportRefused(f"{name} is over the CSV size limit")
    return data


def parse_whoop(paths, columns=None):
    total = 0
    texts = []
    for path in paths:
        if path.lower().endswith(".zip"):
            with safe_zip(path) as z:
                for i in z.infolist():
                    if i.filename.lower().endswith(".csv") and not i.is_dir():
                        try:
                            with z.open(i) as f:
                                data = _read_capped(f, i.filename)
                        except DAMAGED_ENTRY as e:
                            raise ImportRefused(f"the zip is damaged or cut short ({e}); nothing was imported")
                        total += len(data)
                        if total > MAX_CSV_BYTES:
                            raise ImportRefused("the CSV files together are over the size limit")
                        texts.append((i.filename, decode_text(data, i.filename)[0]))
        else:
            if os.path.getsize(path) > MAX_CSV_BYTES:
                raise ImportRefused(f"{path} is over the CSV size limit")
            with open(path, "rb") as f:
                texts.append((os.path.basename(path), decode_text(f.read(), os.path.basename(path))[0]))
    return parse_whoop_texts(texts, columns)


# ---------------------------------------------------------------- writing into the store

def read_export(path, name):
    """A chosen file, saved at ``path`` with the same extension as ``name``, as a parsed result."""
    low = path.lower()
    if low.endswith(".xml"):
        return parse_apple(path)
    if low.endswith(".csv"):
        with open(path, "rb") as f:
            return parse_whoop_texts([(name, decode_text(_read_capped(f, name), name)[0])])
    if low.endswith(".zip"):
        with safe_zip(path) as z:
            apple = any(i.filename.rsplit("/", 1)[-1] == "export.xml" for i in z.infolist())
        return parse_apple(path) if apple else parse_whoop([path])
    raise ImportRefused("choose the export .zip, export.xml, or a WHOOP .csv")


_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def validate(result):
    """Check the whole result before the first write. Raises ImportRefused; nothing is written then."""
    if not isinstance(result, dict) or result.get("source") not in ("apple-health", "whoop"):
        raise ImportRefused("not an import result")
    for d, rec in result.get("days", {}).items():
        if not isinstance(d, str) or not _DAY.match(d):
            raise ImportRefused(f"bad date {d!r}")
        date.fromisoformat(d)
        for k, v in rec.items():
            if k not in DAILY_KEYS or not isinstance(v, (int, float)) or isinstance(v, bool):
                raise ImportRefused(f"{d}: bad field {k!r}")
            lo, hi = RANGES[k]
            if not lo <= v <= hi:
                raise ImportRefused(f"{d}: {k} {v} is outside {lo} to {hi}")
    for w in result.get("workouts", []):
        if not (isinstance(w.get("date"), str) and _DAY.match(w["date"]) and isinstance(w.get("kind"), str)
                and re.fullmatch(r"\d{2}:\d{2}", w.get("start") or "")):
            raise ImportRefused(f"bad workout {w!r}")


def _connection(store):
    return getattr(getattr(store, "db", None), "conn", None) or getattr(store, "con", None)


def apply(store, result, fields=STORE_FIELDS):
    """Write a parsed result through the store's own methods, all or nothing. Re-running it updates the same rows.

    store: the app's health store (upsert_daily(day, source=..., **values), add_workout(...)).
    fields: the daily fields that store keeps; stage hours are only passed when the store has them.
    The whole result is checked first. The writes then run inside one SQLite savepoint on the store's own
    connection, so a failure part way rolls every write of this import back."""
    validate(result)
    source = result["source"]
    dropped = set()
    conn = _connection(store)
    if conn is None:
        raise ImportRefused("this store has no database connection to make the import all-or-nothing; refused")
    conn.execute("SAVEPOINT health_import")
    try:
        for d, rec in result["days"].items():
            keep = {k: v for k, v in rec.items() if k in fields}
            dropped |= set(rec) - set(keep)
            if keep:
                store.upsert_daily(d, source=source, **keep)
        for w in result["workouts"]:
            store.add_workout(w["date"], w["kind"], w["start"], w["duration_min"], w["avg_hr"], w["calories"],
                              source)
    except BaseException:
        conn.execute("ROLLBACK TO health_import")
        conn.execute("RELEASE health_import")
        raise
    conn.execute("RELEASE health_import")
    return {"days": len(result["days"]), "workouts": len(result["workouts"]), "not_stored": sorted(dropped)}


# ---------------------------------------------------------------- command line

def summary(result):
    lines = [f"{result['source']}: {len(result['days'])} days, {len(result['workouts'])} workouts"]
    if result["days"]:
        first, last = min(result["days"]), max(result["days"])
        lines.append(f"  dates {first} to {last}")
        filled = {k: sum(1 for r in result["days"].values() if k in r) for k in DAILY_KEYS}
        lines.append("  days with: " + ", ".join(f"{k} {n}" for k, n in filled.items() if n))
    for f in result.get("files", []):
        lines.append(f"  {f['name']}: {f['kind']}")
    for n in result["notes"]:
        lines.append(f"  note: {n}")
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Preview an Apple Health or WHOOP export import.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("apple")
    a.add_argument("path")
    a.add_argument("--since")
    w = sub.add_parser("whoop")
    w.add_argument("paths", nargs="+")
    w.add_argument("--columns", help="a JSON file mapping your column names to WHOOP's, e.g. a translated export")
    for p in (a, w):
        p.add_argument("--json", help="write the parsed days and workouts to this new file")
    args = ap.parse_args(argv)
    try:
        if args.cmd == "apple":
            since = date.fromisoformat(args.since) if args.since else None
            result = parse_apple(args.path, since)
        else:
            cols = None
            if args.columns:
                with open(args.columns, encoding="utf-8") as f:
                    cols = json.load(f)
                if not isinstance(cols, dict) or not all(isinstance(k, str) and isinstance(v, str)
                                                         for k, v in cols.items()):
                    raise ImportRefused("--columns must be a JSON object of names to names")
            result = parse_whoop(args.paths, cols)
    except ImportRefused as e:
        print(f"refused: {e}", file=sys.stderr)
        return 2
    except (OSError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 3
    print(summary(result))
    if args.json:
        with open(args.json, "x", encoding="utf-8") as f:
            json.dump(result, f, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
