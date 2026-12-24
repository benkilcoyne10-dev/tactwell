"""One schema for Apple Health, WHOOP and Garmin daily summaries (see schema.json). Standard library only.

    python normalize.py apple export.xml
    python normalize.py whoop my_whoop_data.zip
    python normalize.py garmin garmin_export.zip --tz -06:00     (--tz only matters for UTC-only starts)
    python normalize.py --combine apple export.xml whoop w.zip garmin g.zip

normalize_<source>(days) maps one importer's output to the schema. combine() makes one row per day, taking
each field from the first source in PREFER that has it, and says which source it came from.
The importers are the fixed copies in importers/fixed (importers/orig holds the originals unchanged).
"""
import argparse
import datetime as dt
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
FIXED = os.path.join(HERE, "importers", "fixed")
ORIG = os.path.join(HERE, "importers", "orig")
SOURCES = ("apple", "whoop", "garmin")
FIELDS = ["date", "source", "steps", "sleep_minutes", "in_bed_minutes", "nap_minutes", "deep_minutes",
          "light_minutes", "rem_minutes", "awake_minutes", "resting_hr_bpm", "hrv_ms", "hrv_method", "workouts",
          "extra"]
PREFER = {
    "steps": ["apple", "garmin"],
    "sleep_minutes": ["whoop", "garmin", "apple"],
    "in_bed_minutes": ["whoop", "apple", "garmin"],
    "nap_minutes": ["whoop", "apple"],
    "deep_minutes": ["whoop", "garmin"], "light_minutes": ["whoop", "garmin"], "rem_minutes": ["whoop", "garmin"],
    "awake_minutes": ["garmin"],
    "resting_hr_bpm": ["whoop", "garmin", "apple"],
    "hrv": ["whoop", "apple"],
}
_TYPES = None


def load_types():
    global _TYPES
    if _TYPES is None:
        with open(os.path.join(HERE, "schema.json"), encoding="utf-8") as f:
            table = json.load(f)["activity_types"]
        _TYPES = {}
        for kind, names in table.items():
            for n in names:
                _TYPES[squash(n)] = kind
    return _TYPES


def squash(name):
    return re.sub(r"[^a-z]", "", (name or "").lower())


def activity_type(name):
    return load_types().get(squash(name), "other")


def blank(date, source):
    d = {k: None for k in FIELDS}
    d.update(date=date, source=source, workouts=[], extra={})
    return d


def whole(v):
    return None if v is None else int(round(v))


def workout(source_type, start, offset, minutes, km, kcal):
    """start must be 'YYYY-MM-DDTHH:MM'. A bare 'HH:MM' (the original importers' output) is refused: its day is unknown."""
    if not (isinstance(start, str) and re.match(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$", start)):
        raise ValueError("workout start has no date: %r" % (start,))
    return {"type": activity_type(source_type), "source_type": source_type, "start_local": start,
            "utc_offset": offset, "minutes": whole(minutes), "km": None if km is None else round(km, 2),
            "kcal": whole(kcal)}


def normalize_apple(days):
    out = []
    for d in days:
        n = blank(d["date"], "apple")
        n.update(steps=d.get("steps"), sleep_minutes=d.get("sleep_minutes"), in_bed_minutes=d.get("in_bed_minutes"),
                 nap_minutes=d.get("nap_minutes"), resting_hr_bpm=d.get("resting_hr"))
        if d.get("hrv_sdnn_ms") is not None:
            n.update(hrv_ms=d["hrv_sdnn_ms"], hrv_method="sdnn")
        n["workouts"] = [workout(w["type"], w.get("start"), w.get("utc_offset"), w["minutes"], w["km"], w["kcal"])
                         for w in d["workouts"]]
        out.append(n)
    return finish(out)


def normalize_whoop(days):
    out = []
    for d in days:
        n = blank(d["date"], "whoop")
        n.update(sleep_minutes=d.get("sleep_minutes"), in_bed_minutes=d.get("in_bed"), nap_minutes=d.get("nap_minutes"),
                 deep_minutes=d.get("deep"), light_minutes=d.get("light"), rem_minutes=d.get("rem"),
                 resting_hr_bpm=d.get("rhr"))
        if d.get("hrv") is not None:
            n.update(hrv_ms=d["hrv"], hrv_method="rmssd")
        n["extra"] = {k: d[k2] for k, k2 in (("recovery_pct", "recovery"), ("strain", "strain"),
                                             ("sleep_performance_pct", "sleep_performance")) if d.get(k2) is not None}
        n["workouts"] = [workout(w["activity"], w["start"], w.get("utc_offset"), w["minutes"], None, w["kcal"])
                         for w in d["workouts"]]
        out.append(n)
    return finish(out)


def normalize_garmin(days):
    out = []
    for d in days:
        n = blank(d["date"], "garmin")
        n.update(steps=d.get("steps"), sleep_minutes=d.get("sleep_minutes"), in_bed_minutes=d.get("in_bed"),
                 deep_minutes=d.get("deep"), light_minutes=d.get("light"), rem_minutes=d.get("rem"),
                 awake_minutes=d.get("awake"), resting_hr_bpm=d.get("rhr"))
        n["extra"] = {k: d[k2] for k, k2 in (("stress_avg", "stress"), ("sleep_score", "sleep_score"),
                                             ("kcal_day", "kcal")) if d.get(k2) is not None}
        n["workouts"] = [workout(w["type"], w["start"], w.get("utc_offset"), w["minutes"], w["km"], w["kcal"])
                         for w in d["activities"]]
        out.append(n)
    return finish(out)


def finish(rows):
    for r in rows:
        r["workouts"].sort(key=lambda w: w["start_local"])
        for k in ("steps", "sleep_minutes", "in_bed_minutes", "nap_minutes", "resting_hr_bpm", "hrv_ms"):
            r[k] = whole(r[k])
    return rows


def combine(by_source):
    """{source: [normalized days]} -> [{date, field: value, field_from: source}] taking PREFER order."""
    index = {s: {d["date"]: d for d in rows} for s, rows in by_source.items()}
    dates = sorted({d for rows in index.values() for d in rows})
    out = []
    for date in dates:
        row = {"date": date}
        for field, order in PREFER.items():
            for s in order:
                d = index.get(s, {}).get(date)
                key = "hrv_ms" if field == "hrv" else field
                if d is not None and d.get(key) is not None:
                    row[field] = d[key] if field != "hrv" else {"ms": d["hrv_ms"], "method": d["hrv_method"]}
                    row[field + "_from"] = s
                    break
            else:
                row[field] = None
        seen, ws = set(), []
        for s in SOURCES:   # the same workout from two sources is kept once (same type, start within 10 min)
            for w in index.get(s, {}).get(date, {}).get("workouts", []):
                t = dt.datetime.strptime(w["start_local"], "%Y-%m-%dT%H:%M")
                if any(w["type"] == k and abs((t - t2).total_seconds()) <= 600 for k, t2 in seen):
                    continue
                seen.add((w["type"], t))
                ws.append(dict(w, source=s))
        row["workouts"] = sorted(ws, key=lambda w: w["start_local"])
        out.append(row)
    return out


def importers(which="fixed"):
    """The three importer modules, loaded from importers/<which> under their own names."""
    import importlib.util
    mods = {}
    for src, fname in (("apple", "apple_health"), ("whoop", "whoop"), ("garmin", "garmin")):
        path = os.path.join(FIXED if which == "fixed" else ORIG, fname + ".py")
        spec = importlib.util.spec_from_file_location("%s_%s" % (which, fname), path)
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        mods[src] = m
    return mods


def parse_offset(text):
    m = re.match(r"^([+-])(\d{2}):(\d{2})$", text or "")
    if not m:
        raise ValueError("--tz must look like -06:00")
    d = dt.timedelta(hours=int(m.group(2)), minutes=int(m.group(3)))
    return d if m.group(1) == "+" else -d


def load(source, paths, tz=None, which="fixed", mods=None):
    mods = mods or importers(which)
    if source == "apple":
        days, report = mods["apple"].read(paths[0])
        return normalize_apple(days), report
    if source == "whoop":
        days, report = mods["whoop"].read(paths)
        return normalize_whoop(days), report
    if which == "fixed":
        days, report = mods["garmin"].read(paths, default_tz=tz)
    else:
        days, report = mods["garmin"].read(paths)
    return normalize_garmin(days), report


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("items", nargs="+", help="source then file(s): apple FILE | whoop FILE... | garmin FILE...")
    ap.add_argument("--tz", help="UTC offset for Garmin starts given only in UTC, like -06:00")
    ap.add_argument("--combine", action="store_true")
    a = ap.parse_args(argv)
    tz = parse_offset(a.tz) if a.tz else None
    groups, cur = {}, None
    for it in a.items:
        if it in SOURCES:
            cur = groups.setdefault(it, [])
        elif cur is None:
            ap.error("name the source first: apple, whoop or garmin")
        else:
            cur.append(it)
    mods = importers()
    out = {s: load(s, p, tz, mods=mods)[0] for s, p in groups.items()}
    json.dump(combine(out) if a.combine else out, sys.stdout, indent=1)
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
