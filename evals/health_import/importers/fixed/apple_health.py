"""Read an Apple Health export (export.xml, or the export.zip it comes in) into daily summaries.
Standard library only. Streams the file, so memory stays about the same for a 20 MB or a 2 GB export.

    python apple_health.py export.zip                       daily summaries as JSON
    python apple_health.py export.xml --csv days.csv        the same as CSV
    python apple_health.py export.xml --from 2026-01-01     only days from then on

Per day: steps, minutes asleep, minutes in bed, resting heart rate, and workouts (type, minutes, km, kcal).

How it handles the hard parts:
  - Several sources (a phone and a watch both counting steps): steps are put into hour slots per source and
    each hour takes the largest source, so the same walk isn't counted twice. Sleep from several sources is
    joined into one timeline, so overlapping nights aren't counted twice.
  - Exact duplicate records are dropped (those within 200,000 records of their twin; see Recent).
  - Time zones: each record is put on the day it happened where it happened (its own offset), so a trip
    doesn't move a morning walk to the day before. A record that crosses midnight is split between the days.
    Sleep goes on the day you woke up.
  - Units: steps in count; heart rate in count/min, count/s or Hz; distance in km, m, mi, ft or yd;
    energy in kcal, Cal or kJ; duration in min, s or hr. Anything else is skipped and counted.
  - A cut-off file: everything read up to the break is kept, and the result says the file ended early and
    which kind of record it was reading. Exports list records grouped by kind, so any day may be missing
    some data after a cut; the numbers can be too low, never too high.
  - Safety: a file that declares XML entities is refused (that's how "billion laughs" files blow up memory);
    birth date, sex and other personal details in the export are never read.
"""
import argparse
import collections
import csv
import datetime as dt
import io
import json
import re
import sys
import zipfile
import xml.etree.ElementTree as ET

# BEGIN NAME
APP_NAME = "Tactwell"
# END NAME

STEPS = "HKQuantityTypeIdentifierStepCount"
RESTING = "HKQuantityTypeIdentifierRestingHeartRate"
HRV = "HKQuantityTypeIdentifierHeartRateVariabilitySDNN"   # XCHECK FIX 1: HRV was not read at all
NAP_HOURS = (10, 20)   # XCHECK FIX 3: asleep that ends 10:00-19:59 local and lasts under 4 h is a nap
NAP_MAX = dt.timedelta(hours=4)
SLEEP = "HKCategoryTypeIdentifierSleepAnalysis"
ASLEEP = {"HKCategoryValueSleepAnalysisAsleep", "HKCategoryValueSleepAnalysisAsleepUnspecified",
          "HKCategoryValueSleepAnalysisAsleepCore", "HKCategoryValueSleepAnalysisAsleepDeep",
          "HKCategoryValueSleepAnalysisAsleepREM"}
IN_BED = "HKCategoryValueSleepAnalysisInBed"
HR_UNITS = {"count/min": 1.0, "count/s": 60.0, "hz": 60.0, "bpm": 1.0}
KM = {"km": 1.0, "m": 0.001, "mi": 1.609344, "ft": 0.0003048, "yd": 0.0009144}
KCAL = {"kcal": 1.0, "cal": 1.0, "kj": 1 / 4.184}   # "Cal" (capital C) is the food calorie, = kcal
MINUTES = {"min": 1.0, "s": 1 / 60.0, "sec": 1 / 60.0, "hr": 60.0, "h": 60.0}
DATE = re.compile(r"^(\d{4}-\d{2}-\d{2}) (\d{2}:\d{2}:\d{2}) ?([+-]\d{4})$")
HEAD_BYTES = 256 * 1024
MAX_RECORD_HOURS = 48
DEDUPE_WINDOW = 200_000


class ExportError(ValueError):
    pass


class Recent:
    """Remembers the last `size` record keys, to drop exact duplicates in constant memory. Exports list
    records grouped by type and in time order, so a duplicate sits near its twin (Not verified for every
    export; a duplicate further away than this is counted twice)."""

    def __init__(self, size=DEDUPE_WINDOW):
        self.size, self.keys, self.order = size, set(), collections.deque()

    def __contains__(self, key):
        return hash(key) in self.keys

    def add(self, key):
        h = hash(key)
        if h in self.keys:
            return
        self.keys.add(h)
        self.order.append(h)
        if len(self.order) > self.size:
            self.keys.discard(self.order.popleft())


def parse_date(s):
    """'2026-03-04 07:30:00 -0600' -> an aware datetime. None if it can't be read."""
    m = DATE.match((s or "").strip())
    if not m:
        return None
    try:
        return dt.datetime.strptime("%s %s %s" % m.groups(), "%Y-%m-%d %H:%M:%S %z")
    except ValueError:
        return None


def open_export(path):
    """A binary file object for export.xml, from the file itself or from inside export.zip."""
    if zipfile.is_zipfile(path):
        z = zipfile.ZipFile(path)
        names = [n for n in z.namelist() if n.endswith("export.xml") and "cda" not in n.lower()]
        if not names:
            raise ExportError("the zip has no export.xml")
        return z.open(sorted(names, key=len)[0])
    return open(path, "rb")


def check_head(f):
    """Refuse entity declarations in the header. Returns the bytes read so far (put back in front)."""
    head = f.read(HEAD_BYTES)
    if b"<!ENTITY" in head.upper():
        raise ExportError("the file declares XML entities; a real Health export doesn't, so it isn't read")
    if b"<HealthData" not in head and b"<healthdata" not in head.lower():
        raise ExportError("this doesn't look like an Apple Health export (no HealthData at the start)")
    return head


class Chained(io.RawIOBase):
    """The header bytes already read, then the rest of the file."""

    def __init__(self, head, rest):
        self.head, self.rest = head, rest

    def readable(self):
        return True

    def readinto(self, b):
        if self.head:
            n = min(len(b), len(self.head))
            b[:n] = self.head[:n]
            self.head = self.head[n:]
            return n
        data = self.rest.read(len(b))
        b[:len(data)] = data
        return len(data)


# ---- the per-day store ----------------------------------------------------------------------------------------
class Days:
    def __init__(self, since=None):
        self.since = since
        self.step_hours = {}      # (local day, hour) -> {source: steps}
        self.sleep = {}           # wake day -> list of (start, end) asleep, in UTC
        self.bed = {}             # wake day -> list of (start, end) in bed
        self.resting = {}         # day -> [bpm]
        self.hrv = {}             # day -> [ms]  (XCHECK FIX 1)
        self.naps = {}            # day -> list of (start, end) asleep in the daytime (XCHECK FIX 3)
        self.workouts = {}        # day -> [workout]
        self.sources = {}         # day -> set of source names

    def keep(self, day):
        return self.since is None or day >= self.since

    def note_source(self, day, source):
        self.sources.setdefault(day, set()).add(source)

    def add_steps(self, start, end, value, source):
        """Spread the steps over the local hours the record covers."""
        total = (end - start).total_seconds()
        if total <= 0:
            slots = [(start.replace(minute=0, second=0), 1.0)]
        else:
            slots, t = [], start
            while t < end:
                nxt = min(end, t.replace(minute=0, second=0) + dt.timedelta(hours=1))
                slots.append((t.replace(minute=0, second=0), (nxt - t).total_seconds() / total))
                t = nxt
        for hour, share in slots:
            day = hour.date().isoformat()
            if not self.keep(day):
                continue
            key = (day, hour.hour)
            by = self.step_hours.setdefault(key, {})
            by[source] = by.get(source, 0.0) + value * share
            self.note_source(day, source)

    def add_sleep(self, start, end, value, source):
        day = end.date().isoformat()   # the night belongs to the day you woke up
        if not self.keep(day):
            return
        span = (start.astimezone(dt.timezone.utc), end.astimezone(dt.timezone.utc))
        if value in ASLEEP and NAP_HOURS[0] <= end.hour < NAP_HOURS[1] and end - start < NAP_MAX:
            self.naps.setdefault(day, []).append(span)   # XCHECK FIX 3
        elif value in ASLEEP:
            self.sleep.setdefault(day, []).append(span)
        elif value == IN_BED:
            self.bed.setdefault(day, []).append(span)
        else:
            return
        self.note_source(day, source)

    def add_resting(self, start, bpm, source):
        day = start.date().isoformat()
        if self.keep(day):
            self.resting.setdefault(day, []).append(bpm)
            self.note_source(day, source)

    def add_hrv(self, start, ms, source):   # XCHECK FIX 1
        day = start.date().isoformat()
        if self.keep(day):
            self.hrv.setdefault(day, []).append(ms)
            self.note_source(day, source)

    def add_workout(self, start, w, source):
        day = start.date().isoformat()
        if self.keep(day):
            self.workouts.setdefault(day, []).append(w)
            self.note_source(day, source)


def joined_minutes(spans):
    """Minutes covered by the union of (start, end) spans."""
    total, cur = 0.0, None
    for a, b in sorted(spans):
        if cur and a <= cur[1]:
            cur[1] = max(cur[1], b)
            continue
        if cur:
            total += (cur[1] - cur[0]).total_seconds()
        cur = [a, b]
    if cur:
        total += (cur[1] - cur[0]).total_seconds()
    return total / 60.0


def median(xs):
    v = sorted(xs)
    n = len(v)
    return v[n // 2] if n % 2 else (v[n // 2 - 1] + v[n // 2]) / 2


# ---- reading --------------------------------------------------------------------------------------------------
def number(s):
    try:
        v = float(s)
    except (TypeError, ValueError):
        return None
    return v if v == v and abs(v) != float("inf") else None


def workout_from(elem, skipped):
    kind = (elem.get("workoutActivityType") or "HKWorkoutActivityTypeOther").replace("HKWorkoutActivityType", "")
    w = {"type": kind or "Other", "minutes": None, "km": None, "kcal": None}
    dur, du = number(elem.get("duration")), (elem.get("durationUnit") or "min").lower()
    if dur is not None:
        if du in MINUTES:
            w["minutes"] = round(dur * MINUTES[du], 1)
        else:
            skipped["unknown unit"] = skipped.get("unknown unit", 0) + 1
    pairs = [("totalDistance", "totalDistanceUnit", KM, "km"), ("totalEnergyBurned", "totalEnergyBurnedUnit", KCAL, "kcal")]
    for attr, unit_attr, table, key in pairs:
        v = number(elem.get(attr))
        if v is not None:
            u = (elem.get(unit_attr) or "").lower()
            if u in table:
                w[key] = round(v * table[u], 2)
            else:
                skipped["unknown unit"] = skipped.get("unknown unit", 0) + 1
    for st in elem.findall("WorkoutStatistics"):   # newer exports put the totals here
        t, v, u = st.get("type", ""), number(st.get("sum")), (st.get("unit") or "").lower()
        if v is None:
            continue
        if "DistanceWalkingRunning" in t or "DistanceCycling" in t or "DistanceSwimming" in t:
            if w["km"] is None and u in KM:
                w["km"] = round(v * KM[u], 2)
        elif "ActiveEnergyBurned" in t and w["kcal"] is None and u in KCAL:
            w["kcal"] = round(v * KCAL[u], 2)
    for key, hi in (("minutes", 1440), ("km", 1000), ("kcal", 20000)):   # FUZZ2 FIX 1: no impossible workouts
        if w[key] is not None and not 0 <= w[key] <= hi:
            skipped["workout value out of range"] = skipped.get("workout value out of range", 0) + 1
            w[key] = None
    return w


def read(path, since=None):
    """Read the export. Returns (days list, report dict)."""
    report = {"records": 0, "used": 0, "duplicates": 0, "skipped": {}, "ended_early": False,
              "error": None, "reading_when_cut": None}
    store = Days(since)
    seen = Recent()
    last_kind = None
    raw = open_export(path)
    try:
        head = check_head(raw)
        stream = io.BufferedReader(Chained(head, raw), 1 << 20)
        parser = ET.iterparse(stream, events=("start", "end"))
        root = None
        try:
            for event, elem in parser:
                if root is None and event == "start":
                    root = elem
                    continue
                if event != "end" or elem.tag not in ("Record", "Workout"):
                    if event == "end" and elem.tag in ("Me", "ExportDate", "ActivitySummary", "Correlation"):
                        elem.clear()
                        root.clear()
                    continue
                report["records"] += 1
                last_kind = elem.get("type") or elem.get("workoutActivityType") or elem.tag
                handle(elem, store, seen, report)
                elem.clear()
                root.clear()
        except ET.ParseError as e:
            report["ended_early"] = True
            report["error"] = "the file stops or breaks at line %d, column %d" % e.position
            report["reading_when_cut"] = last_kind
    finally:
        raw.close()
    return summarize(store), report


def handle(elem, store, seen, report):
    skipped = report["skipped"]
    start, end = parse_date(elem.get("startDate")), parse_date(elem.get("endDate"))
    if start is None or end is None:
        skipped["bad date"] = skipped.get("bad date", 0) + 1
        return None
    if end < start or (end - start) > dt.timedelta(hours=MAX_RECORD_HOURS):
        skipped["impossible times"] = skipped.get("impossible times", 0) + 1
        return None
    source = (elem.get("sourceName") or "unknown source").strip()
    if elem.tag == "Workout":
        key = ("W", elem.get("workoutActivityType"), elem.get("startDate"), elem.get("endDate"), source)
        if key in seen:
            report["duplicates"] += 1
            return None
        seen.add(key)
        w = workout_from(elem, skipped)
        w["start"] = start.strftime("%Y-%m-%dT%H:%M")   # XCHECK FIX 2: keep the start, local, with its offset
        w["utc_offset"] = start.strftime("%z")[:3] + ":" + start.strftime("%z")[3:]
        store.add_workout(start, w, source)
        report["used"] += 1
        return start.date().isoformat()
    kind = elem.get("type")
    if kind not in (STEPS, RESTING, SLEEP, HRV):
        return start.date().isoformat()
    key = (kind, elem.get("startDate"), elem.get("endDate"), elem.get("value"), source, elem.get("unit"))
    if key in seen:
        report["duplicates"] += 1
        return None
    seen.add(key)
    unit = (elem.get("unit") or "").lower()
    if kind == SLEEP:
        store.add_sleep(start, end, elem.get("value"), source)
    else:
        v = number(elem.get("value"))
        if v is None or v < 0:
            skipped["bad value"] = skipped.get("bad value", 0) + 1
            return None
        if kind == HRV:   # XCHECK FIX 1
            if unit != "ms" or not 1 <= v <= 400:
                skipped["bad value"] = skipped.get("bad value", 0) + 1
                return None
            store.add_hrv(start, v, source)
        elif kind == STEPS:
            if unit != "count":
                skipped["unknown unit"] = skipped.get("unknown unit", 0) + 1
                return None
            if v > 200000:   # FUZZ2 FIX 2: one record can't hold more steps than a day can
                skipped["bad value"] = skipped.get("bad value", 0) + 1
                return None
            store.add_steps(start, end, v, source)
        else:
            if unit not in HR_UNITS:
                skipped["unknown unit"] = skipped.get("unknown unit", 0) + 1
                return None
            bpm = v * HR_UNITS[unit]
            if not 20 <= bpm <= 250:
                skipped["bad value"] = skipped.get("bad value", 0) + 1
                return None
            store.add_resting(start, bpm, source)
    report["used"] += 1
    return end.date().isoformat()


def summarize(store):
    days = set(store.sources) | set(store.naps)
    steps = {}
    for (day, _hour), by in store.step_hours.items():
        steps[day] = steps.get(day, 0.0) + max(by.values())
    out = []
    for day in sorted(days):
        rest = store.resting.get(day)
        out.append({
            "date": day,
            "steps": round(steps[day]) if day in steps else None,
            "sleep_minutes": round(joined_minutes(store.sleep[day])) if day in store.sleep else None,
            "in_bed_minutes": round(joined_minutes(store.bed[day])) if day in store.bed else None,
            "resting_hr": round(median(rest)) if rest else None,
            "hrv_sdnn_ms": round(median(store.hrv[day])) if day in store.hrv else None,   # XCHECK FIX 1
            "nap_minutes": round(joined_minutes(store.naps[day])) if day in store.naps else 0,   # XCHECK FIX 3
            "workouts": store.workouts.get(day, []),
            "sources": sorted(store.sources[day]),
        })
    return out


def write_csv(days, f):
    w = csv.writer(f)
    w.writerow(["date", "steps", "sleep_minutes", "in_bed_minutes", "resting_hr", "workouts", "workout_minutes"])
    for d in days:
        mins = sum(x["minutes"] or 0 for x in d["workouts"])
        w.writerow([d["date"], d["steps"], d["sleep_minutes"], d["in_bed_minutes"], d["resting_hr"],
                    len(d["workouts"]), round(mins, 1) if d["workouts"] else ""])


def main(argv=None):
    p = argparse.ArgumentParser(description=APP_NAME + ": Apple Health export to daily summaries")
    p.add_argument("export", help="export.xml or export.zip")
    p.add_argument("--from", dest="since", help="first day to keep, YYYY-MM-DD")
    p.add_argument("--csv", help="write the days as CSV here")
    p.add_argument("--out", help="write the JSON here (default: print it)")
    a = p.parse_args(argv)
    if a.since and not re.match(r"^\d{4}-\d{2}-\d{2}$", a.since):
        print("--from needs a date like 2026-01-31")
        return 2
    try:
        days, report = read(a.export, a.since)
    except (ExportError, OSError, zipfile.BadZipFile) as e:
        print("Can't read the export: %s" % e)
        return 2
    if a.csv:
        with open(a.csv, "w", newline="", encoding="utf-8") as f:
            write_csv(days, f)
    text = json.dumps({"days": days, "report": report}, indent=1)
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            f.write(text)
    else:
        print(text)
    if report["ended_early"]:
        print("Note: %s. Days read: %d. Any day may be missing some data; export again to be sure."
              % (report["error"], len(days)), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
