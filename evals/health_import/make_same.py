"""Write ONE synthetic week as an Apple Health export, a WHOOP export and a Garmin export, plus the right
answers per source in the schema of schema.json. Standard library only. No real person's data.

    python make_same.py OUT_DIR                     apple_export.xml, whoop.zip, garmin.zip, truth.json
    python make_same.py OUT_DIR --whoop-times local WHOOP times written as local with an offset
    python make_same.py OUT_DIR --pad-mb 500        the Apple export padded with heart-rate records to 500 MB

What is in the week (8 days from 2026-03-02):
  - home at UTC-06:00, then a trip at UTC-08:00 on days 5 to 7
  - a 40-minute daytime nap on day 3 (sleep minutes must not include it)
  - a cycling workout that starts 23:20 local on the trip, which is the next day in UTC
  - a strength workout that Garmin gives only as a UTC timestamp (read with --tz -06:00)
  - HRV as SDNN on Apple and RMSSD on WHOOP (different measures; never compared)
"""
import argparse
import datetime as dt
import json
import os
import random
import sys
import zipfile

START = dt.date(2026, 3, 2)
DAYS = 8
HOME, TRIP = -6, -8
TRIP_DAYS = {4, 5, 6}


def offset_hours(i):
    return TRIP if i in TRIP_DAYS else HOME


def off_text(h, colon=True):
    return "%s%02d%s00" % ("-" if h < 0 else "+", abs(h), ":" if colon else "")


def local(i, hh, mm, day_shift=0):
    """Local wall-clock datetime on day i (+day_shift), naive."""
    d = START + dt.timedelta(days=i + day_shift)
    return dt.datetime(d.year, d.month, d.day, hh, mm)


def truth_week():
    """The real week, one dict per day, in local time."""
    week = []
    for i in range(DAYS):
        day = {
            "i": i, "date": (START + dt.timedelta(days=i)).isoformat(), "off": offset_hours(i),
            "steps": 5000 + 300 * i, "bed": local(i, 22, 30, -1), "asleep": local(i, 23, 0, -1),
            "wake": local(i, 6, 15), "up": local(i, 6, 30), "deep": 90, "rem": 100, "light": 245,
            "rhr": 55 + i % 3, "rmssd": 60 + i, "sdnn": 45 + i, "nap": None, "workouts": [],
        }
        if i == 2:
            day["nap"] = (local(i, 14, 0), local(i, 14, 40))
        if i == 1:
            day["workouts"].append({"apple": "Running", "whoop": "Running", "garmin": "running",
                                    "start": local(i, 17, 0), "minutes": 30, "km": 5.0, "kcal": 320, "garmin_utc_only": False})
        if i == 3:
            day["workouts"].append({"apple": "TraditionalStrengthTraining", "whoop": "Weightlifting",
                                    "garmin": "strength_training", "start": local(i, 7, 0), "minutes": 45, "km": None,
                                    "kcal": 250, "garmin_utc_only": True})
        if i == 5:
            day["workouts"].append({"apple": "Cycling", "whoop": "Cycling", "garmin": "cycling",
                                    "start": local(i, 23, 20), "minutes": 50, "km": 18.0, "kcal": 450, "garmin_utc_only": False})
        week.append(day)
    return week


def expected(week):
    """The right answers per source, in the normalized schema."""
    out = {"apple": [], "whoop": [], "garmin": []}
    for d in week:
        asleep = d["deep"] + d["rem"] + d["light"]
        in_bed = int((d["up"] - d["bed"]).total_seconds() // 60)
        nap = 0 if d["nap"] is None else int((d["nap"][1] - d["nap"][0]).total_seconds() // 60)
        def ws(src):
            res = []
            for w in d["workouts"]:
                kind = {"Running": "running", "Cycling": "cycling"}.get(w["apple"], "strength")
                res.append({"type": kind, "source_type": w[src], "start_local": w["start"].strftime("%Y-%m-%dT%H:%M"),
                            "utc_offset": off_text(d["off"]) if src != "garmin" or w["garmin_utc_only"] else None,
                            "minutes": w["minutes"], "km": None if src == "whoop" else w["km"], "kcal": w["kcal"]})
            return res
        base = {"date": d["date"], "deep_minutes": None, "light_minutes": None, "rem_minutes": None,
                "awake_minutes": None, "hrv_ms": None, "hrv_method": None}
        out["apple"].append(dict(base, source="apple", steps=d["steps"], sleep_minutes=asleep, in_bed_minutes=in_bed,
                                 nap_minutes=nap, resting_hr_bpm=d["rhr"], hrv_ms=d["sdnn"], hrv_method="sdnn",
                                 workouts=ws("apple")))
        out["whoop"].append(dict(base, source="whoop", steps=None, sleep_minutes=asleep, in_bed_minutes=in_bed,
                                 nap_minutes=nap, deep_minutes=d["deep"], light_minutes=d["light"], rem_minutes=d["rem"],
                                 resting_hr_bpm=d["rhr"], hrv_ms=d["rmssd"], hrv_method="rmssd", workouts=ws("whoop")))
        out["garmin"].append(dict(base, source="garmin", steps=d["steps"], sleep_minutes=asleep, in_bed_minutes=in_bed,
                                  nap_minutes=None, deep_minutes=d["deep"], light_minutes=d["light"], rem_minutes=d["rem"],
                                  awake_minutes=in_bed - asleep, resting_hr_bpm=d["rhr"], workouts=ws("garmin")))
    return out


# ---- Apple ----------------------------------------------------------------------------------------------------
APPLE_HEAD = ('<?xml version="1.0" encoding="UTF-8"?>\n<HealthData locale="en_US">\n'
              ' <ExportDate value="2026-03-12 08:00:00 -0600"/>\n <Me HKCharacteristicTypeIdentifierBiologicalSex="HKBiologicalSexNotSet"/>\n')


def a_stamp(t, off):
    return t.strftime("%Y-%m-%d %H:%M:%S ") + off_text(off, colon=False)


def a_rec(kind, src, t0, t1, off, value, unit=None):
    u = ' unit="%s"' % unit if unit else ""
    return (' <Record type="%s" sourceName="%s"%s startDate="%s" endDate="%s" value="%s"/>\n'
            % (kind, src, u, a_stamp(t0, off), a_stamp(t1, off), value))


def write_apple(week, path, pad_mb=0):
    hk = "HKQuantityTypeIdentifier"
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(APPLE_HEAD)
        for d in week:
            o = d["off"]
            f.write(a_rec(hk + "StepCount", "Sample Phone", local(d["i"], 12, 0), local(d["i"], 12, 30), o, d["steps"], "count"))
            f.write(a_rec("HKCategoryTypeIdentifierSleepAnalysis", "Sample Watch", d["bed"], d["up"], o,
                          "HKCategoryValueSleepAnalysisInBed"))
            f.write(a_rec("HKCategoryTypeIdentifierSleepAnalysis", "Sample Watch", d["asleep"], d["wake"], o,
                          "HKCategoryValueSleepAnalysisAsleepUnspecified"))
            if d["nap"]:
                f.write(a_rec("HKCategoryTypeIdentifierSleepAnalysis", "Sample Watch", d["nap"][0], d["nap"][1], o,
                              "HKCategoryValueSleepAnalysisAsleepUnspecified"))
            f.write(a_rec(hk + "RestingHeartRate", "Sample Watch", local(d["i"], 8, 0), local(d["i"], 8, 0), o, d["rhr"], "count/min"))
            f.write(a_rec(hk + "HeartRateVariabilitySDNN", "Sample Watch", local(d["i"], 7, 0), local(d["i"], 7, 1), o, d["sdnn"], "ms"))
            for w in d["workouts"]:
                end = w["start"] + dt.timedelta(minutes=w["minutes"])
                dist = ' totalDistance="%s" totalDistanceUnit="km"' % w["km"] if w["km"] is not None else ""
                f.write(' <Workout workoutActivityType="HKWorkoutActivityType%s" duration="%s" durationUnit="min"%s '
                        'totalEnergyBurned="%s" totalEnergyBurnedUnit="kcal" sourceName="Sample Watch" '
                        'startDate="%s" endDate="%s"/>\n' % (w["apple"], w["minutes"], dist, w["kcal"],
                                                             a_stamp(w["start"], o), a_stamp(end, o)))
        if pad_mb:
            pad(f, week, pad_mb)
        f.write("</HealthData>\n")


def pad(f, week, mb):
    """Heart-rate records (ignored by the importer, and the bulk of a real export) until the file is mb MB."""
    rnd = random.Random(7)
    target = mb * 1024 * 1024
    n = 0
    while f.tell() < target:
        d = week[n % len(week)]
        t = local(d["i"], 9, 0) + dt.timedelta(seconds=(n // len(week)) % 40000)
        chunk = []
        for _ in range(2000):
            chunk.append(a_rec("HKQuantityTypeIdentifierHeartRate", "Sample Watch", t, t, d["off"], rnd.randint(55, 150), "count/min"))
            n += 1
        f.write("".join(chunk))


# ---- WHOOP ----------------------------------------------------------------------------------------------------
def w_time(t, off, mode):
    if mode == "utc":
        return (t - dt.timedelta(hours=off)).strftime("%Y-%m-%d %H:%M:%S") + "Z"
    return t.strftime("%Y-%m-%d %H:%M:%S") + off_text(off)


def csv_text(rows):
    return "\n".join(",".join('"%s"' % c if "," in str(c) else str(c) for c in r) for r in rows) + "\n"


def write_whoop(week, path, mode="utc"):
    cycles = [["Cycle start time", "Cycle end time", "Cycle timezone", "Recovery score %", "Resting heart rate (bpm)",
               "Heart rate variability (ms)", "Day Strain", "Energy burned (cal)"]]
    sleeps = [["Cycle start time", "Cycle timezone", "Sleep onset", "Wake onset", "Sleep performance %",
               "Asleep duration (min)", "In bed duration (min)", "Light sleep duration (min)",
               "Deep (SWS) duration (min)", "REM duration (min)", "Nap"]]
    works = [["Cycle start time", "Cycle timezone", "Workout start time", "Workout end time", "Duration (min)",
              "Activity name", "Activity Strain", "Energy burned (cal)"]]
    for d in week:
        o, tz = d["off"], "UTC" + off_text(d["off"])
        cstart = w_time(d["bed"], o, mode)
        cycles.append([cstart, w_time(d["bed"] + dt.timedelta(hours=24), o, mode), tz, 50 + d["i"], d["rhr"], d["rmssd"],
                       10.0 + d["i"], 2100])
        asleep = d["deep"] + d["rem"] + d["light"]
        in_bed = int((d["up"] - d["bed"]).total_seconds() // 60)
        sleeps.append([cstart, tz, w_time(d["asleep"], o, mode), w_time(d["up"], o, mode), 85, asleep, in_bed,
                       d["light"], d["deep"], d["rem"], "false"])
        if d["nap"]:
            n = int((d["nap"][1] - d["nap"][0]).total_seconds() // 60)
            sleeps.append([cstart, tz, w_time(d["nap"][0], o, mode), w_time(d["nap"][1], o, mode), "", n, n, "", "", "", "true"])
        for w in d["workouts"]:
            end = w["start"] + dt.timedelta(minutes=w["minutes"])
            works.append([cstart, tz, w_time(w["start"], o, mode), w_time(end, o, mode), w["minutes"], w["whoop"], 12.0, w["kcal"]])
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("physiological_cycles.csv", csv_text(cycles))
        z.writestr("sleeps.csv", csv_text(sleeps))
        z.writestr("workouts.csv", csv_text(works))


# ---- Garmin ---------------------------------------------------------------------------------------------------
def write_garmin(week, path):
    daily, sleep, acts = [], [], []
    for d in week:
        daily.append({"calendarDate": d["date"], "totalSteps": d["steps"], "restingHeartRate": d["rhr"],
                      "totalKilocalories": 2100, "averageStressLevel": 30})
        in_bed = int((d["up"] - d["bed"]).total_seconds())
        asleep = (d["deep"] + d["rem"] + d["light"]) * 60
        sleep.append({"calendarDate": d["date"], "deepSleepSeconds": d["deep"] * 60, "lightSleepSeconds": d["light"] * 60,
                      "remSleepSeconds": d["rem"] * 60, "awakeSleepSeconds": in_bed - asleep, "sleepScores": {"overallScore": 80}})
        for k, w in enumerate(d["workouts"]):
            a = {"activityId": 1000 + d["i"] * 10 + k, "activityType": w["garmin"], "duration": w["minutes"] * 60000,
                 "calories": w["kcal"]}
            if w["km"] is not None:
                a["distance"] = w["km"] * 100000
            utc = w["start"] - dt.timedelta(hours=d["off"])
            if w["garmin_utc_only"]:
                a["beginTimestamp"] = int((utc - dt.datetime(1970, 1, 1)).total_seconds() * 1000)
            else:
                a["startTimeLocal"] = w["start"].strftime("%Y-%m-%d %H:%M:%S")
            acts.append(a)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("DI_CONNECT/DI-Connect-Aggregator/UDSFile_2026.json", json.dumps(daily))
        z.writestr("DI_CONNECT/DI-Connect-Wellness/2026_sleepData.json", json.dumps(sleep))
        z.writestr("DI_CONNECT/DI-Connect-Fitness/summarizedActivities.json", json.dumps([{"summarizedActivitiesExport": acts}]))
        z.writestr("DI_CONNECT/DI-Connect-Uploaded-Files/activity_1.fit", b"\x0e\x10fake")


def build(out, whoop_times="utc", pad_mb=0):
    os.makedirs(out, exist_ok=True)
    week = truth_week()
    write_apple(week, os.path.join(out, "apple_export.xml"), pad_mb)
    write_whoop(week, os.path.join(out, "whoop.zip"), whoop_times)
    write_garmin(week, os.path.join(out, "garmin.zip"))
    exp = expected(week)
    with open(os.path.join(out, "truth.json"), "w", encoding="utf-8") as f:
        json.dump(exp, f, indent=1)
    return exp


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("out")
    ap.add_argument("--whoop-times", choices=("utc", "local"), default="utc")
    ap.add_argument("--pad-mb", type=int, default=0)
    a = ap.parse_args(argv)
    build(a.out, a.whoop_times, a.pad_mb)
    print("wrote", a.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
