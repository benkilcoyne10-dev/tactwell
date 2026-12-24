"""Cross-check: read the same synthetic week from all three sources, normalize, and list every field where a
source disagrees with the truth. Standard library only.

    python xcheck.py                 the fixed importers (importers/fixed)
    python xcheck.py --orig          the original importers unchanged (importers/orig), for the before picture
    python xcheck.py --whoop-times local

Exit 0 when nothing disagrees, 1 otherwise. Tolerances: minutes and bpm exact after rounding, km to 0.01.
"""
import argparse
import datetime as dt
import json
import os
import sys
import tempfile

import make_same
import normalize

COMPARE = ["steps", "sleep_minutes", "in_bed_minutes", "nap_minutes", "deep_minutes", "light_minutes",
           "rem_minutes", "awake_minutes", "resting_hr_bpm", "hrv_ms", "hrv_method"]
HOME_TZ = dt.timedelta(hours=make_same.HOME)


def lenient_orig(source, days):
    """The original importers' output in the schema, the way a caller had to read it: a bare HH:MM start is put on the row's
    day, and Apple workouts have no start at all."""
    out = []
    for d in days:
        ws = d.get("workouts", d.get("activities", []))
        fixed = []
        for w in ws:
            w = dict(w)
            s = w.get("start")
            w["start"] = (d["date"] + "T" + s) if s else d["date"] + "T??:??"
            fixed.append(w)
        d = dict(d)
        d["workouts" if "workouts" in d else "activities"] = fixed
        out.append(d)
    real = normalize.workout
    normalize.workout = lambda t, start, off, m, k, c: dict(real(t, start.replace("??:??", "00:00"), off, m, k, c),
                                                          start_local=start)
    try:
        return getattr(normalize, "normalize_" + source)(out)
    finally:
        normalize.workout = real


def load_all(folder, which):
    mods = normalize.importers(which)
    got = {}
    for s in normalize.SOURCES:
        paths = [os.path.join(folder, {"apple": "apple_export.xml", "whoop": "whoop.zip", "garmin": "garmin.zip"}[s])]
        if which == "fixed":
            got[s] = normalize.load(s, paths, tz=HOME_TZ, mods=mods)[0]
        else:
            raw = mods[s].read(paths[0]) if s == "apple" else mods[s].read(paths)
            got[s] = lenient_orig(s, raw[0])
    return got


def diff(got, truth):
    out = []
    for s in normalize.SOURCES:
        g = {d["date"]: d for d in got[s]}
        t = {d["date"]: d for d in truth[s]}
        for date in sorted(set(g) | set(t)):
            a, b = g.get(date), t.get(date)
            if a is None or b is None:
                out.append((s, date, "day", "missing" if a is None else "extra", ""))
                continue
            for f in COMPARE:
                if a.get(f) != b.get(f):
                    out.append((s, date, f, a.get(f), b.get(f)))
            wa = [(w["type"], w["start_local"], w["utc_offset"], w["minutes"], w["km"], w["kcal"]) for w in a["workouts"]]
            wb = [(w["type"], w["start_local"], w["utc_offset"], w["minutes"], w["km"], w["kcal"]) for w in b["workouts"]]
            if wa != wb:
                out.append((s, date, "workouts", wa, wb))
    return out


def run(which="fixed", whoop_times="utc"):
    with tempfile.TemporaryDirectory(prefix="xcheck-") as tmp:
        truth = make_same.build(tmp, whoop_times)
        return diff(load_all(tmp, which), truth)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--orig", action="store_true")
    ap.add_argument("--whoop-times", choices=("utc", "local"), default="utc")
    a = ap.parse_args(argv)
    found = run("orig" if a.orig else "fixed", a.whoop_times)
    for s, date, f, got, want in found:
        print("%-6s %s %-15s got %s, want %s" % (s, date, f, json.dumps(got), json.dumps(want)))
    print("%d disagreement(s)" % len(found))
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
