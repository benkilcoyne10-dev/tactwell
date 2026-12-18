"""Read a Garmin account data export (the zip Garmin sends when you ask for your data) into daily steps,
sleep, stress and activities. Standard library only. Uses the JSON summary files; FIT files are out of scope
and only counted. Where each value sits lives in garmin_layout.json, so a changed export needs only a new
line there.

    python garmin.py garmin_export.zip
    python garmin.py garmin_export.zip --csv days.csv
    python garmin.py UDSFile_2026.json some_sleepData.json     # loose JSON files work too

Which day a value goes on (Not verified against Garmin Connect):
  - daily summaries and sleep use their own calendar date (Garmin dates a night by the morning)
  - an activity goes on the local day it started
A file that matches no layout, or a zip with no summary files, is refused with what was found and what was
looked for.
"""
import argparse
import csv
import datetime as dt
import fnmatch
import json
import os
import re
import sys
import zipfile

# BEGIN NAME
APP_NAME = "Tactwell"
# END NAME

HERE = os.path.dirname(os.path.abspath(__file__))
MAX_FILES = 5000              # entries in the zip
MAX_JSON_BYTES = 100 * 1024 * 1024   # one JSON file
MAX_TOTAL_BYTES = 500 * 1024 * 1024  # all JSON read
MAX_RATIO = 200               # unpacked size / packed size
RANGES = {"steps": (0, 200000), "stress": (0, 100), "rhr": (20, 250), "kcal": (0, 20000),
          "deep": (0, 1440), "light": (0, 1440), "rem": (0, 1440), "awake": (0, 1440), "score": (0, 100),
          "minutes": (0, 2880), "km": (0, 1000)}
DIVIDE = {"s": 60.0, "ms": 60000.0, "min": 1.0, "cm": 100000.0, "m": 1000.0, "km": 1.0}
DAY_FIELDS = ["date", "steps", "sleep_minutes", "deep", "light", "rem", "awake", "sleep_score", "stress", "rhr",
              "kcal", "activities"]


class LayoutError(ValueError):
    pass


def load_layout(path=None):
    with open(path or os.path.join(HERE, "garmin_layout.json"), encoding="utf-8") as f:
        return json.load(f)["kinds"]


_STEP = re.compile(r"^([^\[\]]+)(?:\[([^=\]]+)=([^\]]*)\])?$")


def get(record, path):
    """Value at 'a.b' or 'a[type=TOTAL].b' inside record, or None."""
    cur = record
    for part in path.split("."):
        m = _STEP.match(part)
        if not m or not isinstance(cur, dict):
            return None
        cur = cur.get(m.group(1))
        if m.group(2) is not None:
            if not isinstance(cur, list):
                return None
            cur = next((x for x in cur if isinstance(x, dict) and str(x.get(m.group(2))) == m.group(3)), None)
    return cur


def pick(record, names):
    for n in names:
        v = get(record, n)
        if v is not None and v != "":
            return v
    return None


def has(record, layout):
    return all(pick(record, layout["fields"][n]) is not None for n in layout["needs"])


def records(obj, layout, depth=0):
    """Every dict in obj (lists and wrapper dicts, 4 levels deep) that has the layout's needed fields."""
    out = []
    if depth > 4:
        return out
    if isinstance(obj, dict):
        if has(obj, layout):
            return [obj]
        for v in obj.values():
            if isinstance(v, (list, dict)):
                out.extend(records(v, layout, depth + 1))
    elif isinstance(obj, list):
        for v in obj:
            out.extend(records(v, layout, depth + 1))
    return out


def kind_by_name(name, layouts):
    base = name.rsplit("/", 1)[-1].lower()
    for kind, layout in layouts.items():
        if any(fnmatch.fnmatch(base, p) for p in layout["files"]):
            return kind
    return None


def number(v):
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(str(v).strip().replace(",", ""))
    except ValueError:
        return None


def to_time(v):
    """Local datetime from an ISO-like string. Epoch milliseconds are UTC, not local: they are returned
    as an aware UTC time so the caller can tell (XCHECK FIX 6: they used to be read as local time)."""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        try:   # FUZZ2 FIX 7: NaN, Infinity or a huge epoch used to crash here
            return dt.datetime(1970, 1, 1, tzinfo=dt.timezone.utc) + dt.timedelta(milliseconds=v)
        except (ValueError, OverflowError):
            return None
    if isinstance(v, str):
        s = v.strip().replace("T", " ")
        s = re.sub(r"(\.\d+)?(Z|[+-]\d\d:?\d\d)?$", "", s)
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
            try:
                return dt.datetime.strptime(s, fmt)
            except ValueError:
                pass
    return None


def to_date(v):
    t = to_time(v)
    return t.date().isoformat() if t else None


def gather(paths):
    """(files, skipped): files yields (name, bytes) one JSON file at a time, so only one file is in memory
    (XCHECK FIX 8: all JSON files, up to 500 MB, used to be held at once). skipped fills in as files are read."""
    skipped = {}
    return _each_json(paths, skipped), skipped


def _each_json(paths, skipped):
    total = 0
    for p in paths:
        if zipfile.is_zipfile(p):
            with zipfile.ZipFile(p) as z:
                infos = z.infolist()
                if len(infos) > MAX_FILES:
                    raise LayoutError("the zip has %d entries; at most %d are read" % (len(infos), MAX_FILES))
                for i in infos:
                    n = i.filename
                    if i.is_dir():
                        continue
                    if "__MACOSX/" in n or n.rsplit("/", 1)[-1].startswith("._"):
                        continue
                    if not n.lower().endswith(".json"):
                        ext = n.rsplit(".", 1)[-1].lower() if "." in n.rsplit("/", 1)[-1] else "no extension"
                        key = "FIT files (out of scope)" if ext == "fit" else "other files (.%s)" % ext
                        skipped[key] = skipped.get(key, 0) + 1
                        continue
                    if i.file_size > MAX_JSON_BYTES:
                        raise LayoutError("%s is over %d MB" % (n, MAX_JSON_BYTES // 1024 // 1024))
                    if i.compress_size and i.file_size / i.compress_size > MAX_RATIO and i.file_size > 1024 * 1024:
                        raise LayoutError("%s unpacks to %d times its size; refused" % (n, i.file_size // i.compress_size))
                    total += i.file_size
                    if total > MAX_TOTAL_BYTES:
                        raise LayoutError("the JSON files add up to over %d MB" % (MAX_TOTAL_BYTES // 1024 // 1024))
                    with z.open(i) as f:
                        data = f.read(MAX_JSON_BYTES + 1)
                    if len(data) > MAX_JSON_BYTES:
                        raise LayoutError("%s is over %d MB" % (n, MAX_JSON_BYTES // 1024 // 1024))
                    yield n, data
        else:
            if os.path.getsize(p) > MAX_JSON_BYTES:
                raise LayoutError("%s is over %d MB" % (os.path.basename(p), MAX_JSON_BYTES // 1024 // 1024))
            with open(p, "rb") as f:
                data = f.read()
            yield os.path.basename(p), data


def classify(name, obj, layouts):
    """(kind, records) for one file: by its name first, then by what's inside. (None, []) if nothing fits."""
    k = kind_by_name(name, layouts)
    if k:
        recs = records(obj, layouts[k])
        if recs:
            return k, recs
    best = (0, None, [])
    for kind, layout in layouts.items():
        recs = records(obj, layout)
        score = sum(pick(r, names) is not None for r in recs for names in layout["fields"].values())
        if score > best[0]:
            best = (score, kind, recs)
    return best[1], best[2]


def first_keys(obj):
    for r in records(obj, {"needs": [], "fields": {}}):
        if isinstance(r, dict):
            return sorted(r)[:15]
    return []


def read(paths, layouts=None, default_tz=None):
    """-> (days, report). Raises LayoutError when no file could be used."""
    layouts = layouts or load_layout()
    files, skipped_files = gather(paths)
    days, report = {}, {"files": [], "skipped": {}, "skipped_files": skipped_files, "unknown_files": [],
                        "unknown_count": 0, "notes": []}
    seen_daily, seen_sleep, seen_acts = {}, {}, set()

    def skip(why):
        report["skipped"][why] = report["skipped"].get(why, 0) + 1

    def day(d):
        if d not in days:
            days[d] = {"date": d, "steps": None, "sleep_minutes": None, "deep": None, "light": None, "rem": None,
                       "awake": None, "sleep_score": None, "stress": None, "rhr": None, "kcal": None,
                       "activities": []}
        return days[d]

    def value(rec, layout, field):
        raw = pick(rec, layout["fields"].get(field, []))
        v = number(raw)
        if v is None:
            if raw is not None:
                skip("%s not a number" % field)
            return None
        if field == "stress" and v < 0:   # Garmin marks too little data with negative stress (Not verified)
            return None
        unit = layout.get("units", {}).get(field)
        if unit:
            v = v / DIVIDE[unit]
        lo, hi = RANGES.get(field, (float("-inf"), float("inf")))
        if not lo <= v <= hi:
            skip("%s out of range" % field)
            return None
        return v

    def unknown(entry):
        report["unknown_count"] += 1
        if len(report["unknown_files"]) < 20:
            report["unknown_files"].append(entry)

    n_files = 0
    for name, data in files:
        n_files += 1
        try:
            obj = json.loads(data.decode("utf-8-sig"))
        except (UnicodeDecodeError, ValueError):
            unknown({"name": name, "why": "not valid JSON"})
            continue
        kind, recs = classify(name, obj, layouts)
        if not kind:
            unknown({"name": name, "why": "no known layout", "keys": first_keys(obj)})
            continue
        layout = layouts[kind]
        report["files"].append({"name": name, "kind": kind, "records": len(recs)})
        for rec in recs:
            if kind == "activities":
                start = to_time(pick(rec, layout["fields"]["start"]))
                offset = None
                if start is not None and start.tzinfo is not None:   # XCHECK FIX 6
                    shift = default_tz if default_tz is not None else dt.timedelta(0)
                    if default_tz is None:
                        skip("start only in UTC, no --tz (kept at +00:00)")
                    start = (start + shift).replace(tzinfo=None)
                    offset = "%s%02d:%02d" % ("-" if shift < dt.timedelta(0) else "+",
                                              abs(shift).seconds // 3600, abs(shift).seconds % 3600 // 60)
                if not start:
                    skip("bad time")
                    continue
                typ = pick(rec, layout["fields"]["type"])
                if isinstance(typ, dict):
                    typ = typ.get("typeKey")
                aid = pick(rec, layout["fields"].get("id", []))
                key = ("id", aid) if aid is not None else ("time", start, typ)
                if key in seen_acts:
                    skip("duplicate activity")
                    continue
                seen_acts.add(key)
                mins = value(rec, layout, "minutes")
                km = value(rec, layout, "km")
                kcal = value(rec, layout, "kcal")
                day(start.date().isoformat())["activities"].append({
                    "type": str(typ or "unknown"), "start": start.strftime("%Y-%m-%dT%H:%M"),   # XCHECK FIX 5
                    "minutes": round(mins, 1) if mins is not None else None,
                    "km": round(km, 2) if km is not None else None,
                    "kcal": round(kcal) if kcal is not None else None, "utc_offset": offset})
                continue
            d = to_date(pick(rec, layout["fields"]["date"]))
            if not d:
                skip("bad date")
                continue
            if kind == "daily":
                vals = {f: value(rec, layout, f) for f in ("steps", "stress", "rhr", "kcal")}
                if d in seen_daily:
                    if vals == seen_daily[d]:
                        skip("duplicate day")
                        continue
                    if sum(v is not None for v in vals.values()) <= sum(v is not None for v in seen_daily[d].values()):
                        skip("second daily summary for a day")
                        continue
                    skip("second daily summary for a day")
                seen_daily[d] = vals
                row = day(d)
                for f, v in vals.items():
                    row[f] = round(v) if v is not None else None
            else:
                vals = {f: value(rec, layout, f) for f in ("deep", "light", "rem", "awake", "score")}
                if d in seen_sleep:
                    skip("duplicate day" if vals == seen_sleep[d] else "second sleep for a day")
                    continue
                seen_sleep[d] = vals
                row = day(d)
                for f in ("deep", "light", "rem", "awake"):
                    row[f] = round(vals[f]) if vals[f] is not None else None
                parts = [vals[f] for f in ("deep", "light", "rem")]
                row["sleep_minutes"] = round(sum(p for p in parts if p is not None)) if any(p is not None for p in parts) else None
                row["sleep_score"] = round(vals["score"]) if vals["score"] is not None else None
                if row["sleep_minutes"] is not None and vals["awake"] is not None:   # XCHECK FIX 7: time in bed
                    row["in_bed"] = row["sleep_minutes"] + round(vals["awake"])

    if not report["files"]:
        lines = ["No Garmin summary data found."]
        if not n_files:
            lines.append("There were no JSON files%s." % (
                " (only %s)" % ", ".join("%d %s" % (n, k) for k, n in sorted(skipped_files.items())) if skipped_files else ""))
        for u in report["unknown_files"][:10]:
            lines.append("%s: %s%s" % (u["name"], u["why"],
                                       "; keys found: %s" % ", ".join(u["keys"]) if u.get("keys") else ""))
        for kind, layout in layouts.items():
            lines.append("%s files are named like %s and have %s." % (
                kind.capitalize(), " or ".join(layout["files"]), ", ".join(layout["fields"][n][0] for n in layout["needs"])))
        lines.append("If Garmin renamed a key, add the new name to garmin_layout.json.")
        raise LayoutError("\n".join(lines))
    kinds = {f["kind"] for f in report["files"]}
    for kind, msg in (("daily", "No daily summaries, so steps and stress are missing."),
                      ("sleep", "No sleep file, so sleep minutes are missing."),
                      ("activities", "No activities file.")):
        if kind not in kinds:
            report["notes"].append(msg)
    for d in days.values():
        d["activities"].sort(key=lambda a: a["start"])
    return [days[k] for k in sorted(days)], report


def write_csv(days, f):
    w = csv.writer(f, lineterminator="\n")
    w.writerow(DAY_FIELDS)
    for d in days:
        w.writerow(["" if d[k] is None else (len(d[k]) if k == "activities" else d[k]) for k in DAY_FIELDS])


def main(argv=None):
    p = argparse.ArgumentParser(description=APP_NAME + ": Garmin export to daily summaries")
    p.add_argument("paths", nargs="+", help="the export zip, or its JSON files")
    p.add_argument("--layout", help="a different layout table (default garmin_layout.json)")
    p.add_argument("--csv")
    p.add_argument("--out")
    a = p.parse_args(argv)
    try:
        layouts = load_layout(a.layout) if a.layout else None
        days, report = read(a.paths, layouts)
    except (LayoutError, OSError, zipfile.BadZipFile) as e:
        print("Can't read the Garmin export:\n%s" % e)
        return 2
    if a.csv:
        with open(a.csv, "w", encoding="utf-8", newline="") as f:
            write_csv(days, f)
    text = json.dumps({"days": days, "report": report}, indent=1)
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            f.write(text)
    if not a.csv and not a.out:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
