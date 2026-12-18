"""Read a WHOOP data export (the zip, or its CSV files) into daily recovery, strain and sleep.
Standard library only. Which header means what lives in whoop_columns.json, so a changed export needs
only a new line there.

    python whoop.py my_whoop_data.zip
    python whoop.py physiological_cycles.csv sleeps.csv workouts.csv --csv days.csv

Per day: recovery %, day strain, resting heart rate, HRV, minutes asleep, sleep performance %, deep, REM and
light minutes, nap minutes, and workouts (activity, minutes, strain, kcal).

Which day a row goes on (Not verified against the WHOOP app):
  - a sleep goes on the day you woke up (local time as written)
  - a cycle that starts after noon goes on the next day (it starts when you fall asleep), one that starts
    before noon on its own day
  - a workout goes on the day it started
A file whose headers don't match any layout is refused with a list of what was found and what was missing.
"""
import argparse
import csv
import datetime as dt
import io
import json
import os
import re
import sys
import zipfile

# BEGIN NAME
APP_NAME = "Tactwell"
# END NAME

HERE = os.path.dirname(os.path.abspath(__file__))
MAX_FILE_BYTES = 50 * 1024 * 1024
MAX_FILES = 20
TIME_FORMATS = ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M:%S", "%m/%d/%Y %H:%M:%S", "%m/%d/%Y %H:%M")
RANGES = {"recovery": (0, 100), "strain": (0, 21), "rhr": (20, 250), "hrv": (1, 400), "performance": (0, 100),
          "asleep": (0, 1440), "in_bed": (0, 1440), "light": (0, 1440), "deep": (0, 1440), "rem": (0, 1440),
          "minutes": (0, 1440), "kcal": (0, 20000), "avg_hr": (20, 250)}


class LayoutError(ValueError):
    pass


def norm(header):
    """'Deep (SWS) duration (min)' -> 'deep sws duration'. Units in brackets and % signs are dropped."""
    h = (header or "").strip().lstrip("﻿").lower()
    h = re.sub(r"\((?:min|ms|bpm|cal|kcal|kj|%|s)\)", "", h)
    h = re.sub(r"[%()]", " ", h)
    return re.sub(r"\s+", " ", h).strip()


def load_columns(path=None):
    with open(path or os.path.join(HERE, "whoop_columns.json"), encoding="utf-8") as f:
        return json.load(f)["files"]


def match(headers, layout):
    """{field: header} for the headers this layout knows."""
    found = {}
    by_norm = {norm(h): h for h in headers}
    for field, names in layout["fields"].items():
        for name in names:
            if norm(name) in by_norm:
                found[field] = by_norm[norm(name)]
                break
    return found


def pick_kind(name, headers, layouts):
    """(kind, {field: header}) for the best fitting layout, or a LayoutError that says what's missing."""
    fits = []
    for kind, layout in layouts.items():
        got = match(headers, layout)
        if all(n in got for n in layout["needs"]):
            hint = 1 if kind.rstrip("s") in name.lower() else 0
            fits.append((len(got) + hint, kind, got))
    if fits:
        fits.sort(key=lambda x: (-x[0], x[1]))
        return fits[0][1], fits[0][2]
    lines = ["%s: the columns don't match a known WHOOP layout." % name,
             "Columns found: %s" % (", ".join(headers) or "none")]
    for kind, layout in layouts.items():
        got = match(headers, layout)
        missing = [layout["fields"][n][0] for n in layout["needs"] if n not in got]
        lines.append("As a %s file it would need: %s" % (kind, ", ".join(missing)))
    lines.append("If WHOOP renamed a column, add the new name to whoop_columns.json.")
    raise LayoutError("\n".join(lines))


def read_csv(text):
    """(headers, rows) with the delimiter and decimal comma worked out."""
    text = text.lstrip("﻿")
    first = text.split("\n", 1)[0]
    delim = max([",", ";", "\t"], key=first.count)
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delim)
    try:
        headers = next(reader)
    except StopIteration:
        return [], [], delim
    rows = []
    for r in reader:
        if not any(c.strip() for c in r):
            continue
        rows.append(r)
    return headers, rows, delim


def number(text, delim):
    t = (text or "").strip().rstrip("%")
    if not t:
        return None
    if delim == ";" and re.match(r"^-?\d+,\d+$", t):
        t = t.replace(",", ".")
    try:
        v = float(t)
    except ValueError:
        return None
    return v if v == v and abs(v) != float("inf") else None


TZ_COL = re.compile(r"^(?:UTC|GMT)?\s*([+-])(\d{1,2}):?(\d{2})?$")


def offset_of(text):
    """'UTC-06:00', '-0600' or '-6' -> timedelta. None if unreadable. (XCHECK FIX 4)"""
    m = TZ_COL.match((text or "").strip())
    if not m:
        return None
    d = dt.timedelta(hours=int(m.group(2)), minutes=int(m.group(3) or 0))
    if int(m.group(3) or 0) >= 60 or d > dt.timedelta(hours=14):   # FUZZ2 FIX 3: no offset beyond 14 hours
        return None
    return d if m.group(1) == "+" else -d


def utc_only(text, tz):
    """True when a time is UTC and the row has no readable time zone, so its day may be off (XCHECK FIX 4)."""
    return (text or "").strip().endswith("Z") and offset_of(tz) is None


def when(text, tz=None):
    """Local wall-clock time. A time ending in Z is UTC and is moved to the row's time zone column;
    a time with its own offset is already local. (XCHECK FIX 4: Z times used to be read as local.)"""
    t = (text or "").strip()
    utc = t.endswith("Z")
    t = re.sub(r"(Z|[+-]\d{2}:?\d{2})$", "", t)
    shift = offset_of(tz) if utc else None   # UTC with no time zone column stays UTC (see utc_only)
    for fmt in TIME_FORMATS:
        try:
            v = dt.datetime.strptime(t, fmt)
            return v + shift if shift is not None else v
        except (ValueError, OverflowError):   # FUZZ2 FIX 4: 9999-12-31 plus an offset ran past the last date
            continue
    return None


def cycle_day(start):
    return (start.date() + dt.timedelta(days=1 if start.hour >= 12 else 0)).isoformat()


def gather(paths):
    """[(name, text)] from CSV files and zips. Zips are read member by member with size limits."""
    out = []
    for p in paths:
        if zipfile.is_zipfile(p):
            with zipfile.ZipFile(p) as z:
                members = [i for i in z.infolist() if i.filename.lower().endswith(".csv")
                           and "__macosx" not in i.filename.lower() and not os.path.basename(i.filename).startswith("._")]
                if len(members) > MAX_FILES:
                    raise LayoutError("the zip has %d CSV files; at most %d are read" % (len(members), MAX_FILES))
                for i in members:
                    if i.file_size > MAX_FILE_BYTES:
                        raise LayoutError("%s is over %d MB" % (i.filename, MAX_FILE_BYTES // 1024 // 1024))
                    with z.open(i) as f:
                        data = f.read(MAX_FILE_BYTES + 1)
                    out.append((os.path.basename(i.filename), data.decode("utf-8-sig", errors="replace")))
        else:
            if os.path.getsize(p) > MAX_FILE_BYTES:
                raise LayoutError("%s is over %d MB" % (os.path.basename(p), MAX_FILE_BYTES // 1024 // 1024))
            with open(p, encoding="utf-8-sig", errors="replace") as f:
                out.append((os.path.basename(p), f.read()))
    if not out:
        raise LayoutError("no CSV files found")
    return out


def read(paths, layouts=None):
    """Returns (days list, report). Raises LayoutError for a file no layout fits."""
    layouts = layouts or load_columns()
    days, report = {}, {"files": [], "skipped": {}, "notes": []}

    def skip(why):
        report["skipped"][why] = report["skipped"].get(why, 0) + 1

    def day(d):
        return days.setdefault(d, {"date": d, "recovery": None, "strain": None, "rhr": None, "hrv": None,
                                   "sleep_minutes": None, "sleep_performance": None, "deep": None, "rem": None,
                                   "light": None, "in_bed": None, "nap_minutes": 0, "workouts": []})

    for name, text in gather(paths):
        headers, rows, delim = read_csv(text)
        kind, cols = pick_kind(name, headers, layouts)
        report["files"].append({"name": name, "kind": kind, "rows": len(rows),
                                "unused_columns": [h for h in headers if h not in cols.values()]})
        idx = {f: headers.index(h) for f, h in cols.items()}

        def get(r, f):
            i = idx.get(f)
            return r[i] if i is not None and i < len(r) else None

        def num(r, f):
            v = number(get(r, f), delim)
            if v is not None and f in RANGES and not RANGES[f][0] <= v <= RANGES[f][1]:
                skip("%s out of range" % f)
                return None
            return v

        for r in rows:
            if len(r) < len(headers):
                skip("row cut short")
                continue
            if kind == "cycles":
                start = when(get(r, "cycle_start"), get(r, "tz"))
                if start and utc_only(get(r, "cycle_start"), get(r, "tz")):
                    skip("UTC time with no time zone (kept; day may be off)")
                if not start:
                    skip("bad time")
                    continue
                d = day(cycle_day(start))
                for f in ("recovery", "strain", "rhr", "hrv"):
                    v = num(r, f)
                    if v is not None:
                        d[f] = round(v, 1) if f == "strain" else round(v)
            elif kind == "sleeps":
                wake = when(get(r, "wake"), get(r, "tz"))
                if wake and utc_only(get(r, "wake"), get(r, "tz")):
                    skip("UTC time with no time zone (kept; day may be off)")
                if not wake:
                    skip("bad time")
                    continue
                d = day(wake.date().isoformat())
                if (get(r, "nap") or "").strip().lower() in ("true", "yes", "1"):
                    v = num(r, "asleep")
                    if d["nap_minutes"] + round(v or 0) > 1440:   # FUZZ2 FIX 5: naps can't add up to over a day
                        skip("naps add up to over a day")
                        continue
                    d["nap_minutes"] += round(v or 0)
                    continue
                if d["sleep_minutes"] is not None:
                    skip("second main sleep on a day")
                    continue
                for f, key in (("asleep", "sleep_minutes"), ("performance", "sleep_performance"), ("deep", "deep"),
                               ("rem", "rem"), ("light", "light"), ("in_bed", "in_bed")):
                    v = num(r, f)
                    if v is not None:
                        d[key] = round(v)
            else:
                start = when(get(r, "w_start"), get(r, "tz"))
                if not start:
                    skip("bad time")
                    continue
                w = {"activity": (get(r, "activity") or "Activity").strip() or "Activity",
                     "start": start.strftime("%Y-%m-%dT%H:%M"), "minutes": num(r, "minutes"), "strain": num(r, "strain"),
                     "kcal": num(r, "kcal")}
                end = when(get(r, "w_end"), get(r, "tz"))
                tzv = offset_of(get(r, "tz"))
                if utc_only(get(r, "w_start"), get(r, "tz")):
                    skip("UTC time with no time zone (kept; day may be off)")
                    tzv = dt.timedelta(0)
                w["utc_offset"] = None if tzv is None else "%s%02d:%02d" % (
                    "-" if tzv < dt.timedelta(0) else "+", abs(tzv).seconds // 3600, abs(tzv).seconds % 3600 // 60)
                if w["minutes"] is None and end and end >= start:
                    if (end - start) > dt.timedelta(days=1):   # FUZZ2 FIX 6: start and end over a day apart
                        skip("workout over a day long")
                    else:
                        w["minutes"] = round((end - start).total_seconds() / 60, 1)
                day(start.date().isoformat())["workouts"].append(w)
    if not any(f["kind"] == "sleeps" for f in report["files"]):
        report["notes"].append("No sleeps file, so sleep minutes are missing.")
    report["notes"].append("WHOOP exports have no step count.")
    return [days[k] for k in sorted(days)], report


def write_csv(days, f):
    keys = ["date", "recovery", "strain", "rhr", "hrv", "sleep_minutes", "sleep_performance", "deep", "rem",
            "light", "in_bed", "nap_minutes"]
    w = csv.writer(f)
    w.writerow(keys + ["workouts"])
    for d in days:
        w.writerow([d[k] if d[k] is not None else "" for k in keys] + [len(d["workouts"])])


def main(argv=None):
    p = argparse.ArgumentParser(description=APP_NAME + ": WHOOP export to daily summaries")
    p.add_argument("paths", nargs="+", help="the export zip, or its CSV files")
    p.add_argument("--columns", help="a different column table (default whoop_columns.json)")
    p.add_argument("--csv")
    p.add_argument("--out")
    a = p.parse_args(argv)
    try:
        days, report = read(a.paths, load_columns(a.columns) if a.columns else None)
    except (LayoutError, OSError, zipfile.BadZipFile, ValueError) as e:
        print("Can't read the WHOOP export:\n%s" % e)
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
    return 0


if __name__ == "__main__":
    sys.exit(main())
