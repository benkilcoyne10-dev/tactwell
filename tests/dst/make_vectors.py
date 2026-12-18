"""Write vectors.json: test vectors for quiet hours, a 9 PM bedtime, reminders and ramps in US Central time.

    python make_vectors.py            write vectors.json
    python make_vectors.py --check    exit 1 if vectors.json differs from what this would write

Years 2026 to 2028. Every instant is UTC ("2026-03-08T08:00Z"); every wall time is Central ("02:30").
"""
import datetime as dt
import json
import os
import sys

import dst

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "vectors.json")
D = dt.date
M = dt.timedelta(minutes=1)
YEARS = (2026, 2027, 2028)


def u(s):
    return dst.parse(s)


def build():
    v = {"about": "US Central time test vectors. Instants are UTC; wall times are Central. Rules in README.md.",
         "rules": [
             "A wall time that never happens (2:00 to 2:59 AM on the March change day) happens at the jump, 3:00 AM CDT.",
             "A wall time that happens twice (1:00 to 1:59 AM on the November change day): reminders and ramps use the first (CDT).",
             "Quiet hours are one window per night: from the first time the clock shows the start to the last time it shows the end.",
             "Quiet hours with start equal to end are off.",
             "A ramp lasts its minutes of real time and reaches 100 at its end time.",
         ],
         "bounds": [], "to_local": [], "quiet": [], "night_length": [], "next_fire": [], "ramp": []}

    for y in YEARS:
        s, e = dst.dst_bounds(y)
        v["bounds"].append({"year": y, "dst_start": dst.iso(s), "dst_end": dst.iso(e)})
        for t, why in ((s - M, "last minute of standard time"), (s, "clock jumps 1:59 to 3:00"),
                       (e - M, "last minute of daylight time"), (e, "clock goes back to 1:00"),
                       (e + 30 * M, "1:30 the second time")):
            v["to_local"].append({"utc": dst.iso(t), "local": dst.api_to_local(dst.iso(t)), "why": why})

    windows = [("22:00", "07:00", "typical night"), ("21:00", "06:30", "9 PM bedtime"),
               ("23:00", "01:30", "ends inside the repeated hour"), ("01:00", "03:00", "covers both change hours"),
               ("02:30", "05:00", "starts in the missing hour"), ("09:00", "17:00", "daytime, no midnight"),
               ("07:00", "07:00", "start equals end: off")]
    nights = []
    for y in YEARS:
        s, e = dst.dst_bounds(y)
        sd, ed = (s + dst.STD).date(), (e + dst.DAY).date()
        nights += [(sd - dt.timedelta(days=1), "night before the March change"),
                   (ed - dt.timedelta(days=1), "night before the November change"),
                   (sd + dt.timedelta(days=7), "ordinary night a week later")]
    for start, end, wname in windows:
        for night, nname in nights:
            w = dst.quiet_window(night, start, end)
            if w is None:
                probes = [dst.at(night, "12:00"), dst.at(night, "23:00")]
                v["night_length"].append({"night": night.isoformat(), "start": start, "end": end,
                                          "minutes": 0, "why": wname})
            else:
                a, b = w
                probes = [a - M, a, b - M, b, a + (b - a) / 2]
                if dst.kind(dt.datetime.combine(night + dt.timedelta(days=1), dt.time(1, 30))) == "twice":
                    probes += [u(f"{night + dt.timedelta(days=1)}T06:45Z".replace(" ", "")),
                               u(f"{night + dt.timedelta(days=1)}T07:45Z".replace(" ", ""))]
                v["night_length"].append({"night": night.isoformat(), "start": start, "end": end,
                                          "start_utc": dst.iso(a), "end_utc": dst.iso(b),
                                          "minutes": int((b - a).total_seconds() // 60), "why": f"{wname}; {nname}"})
            seen = set()
            for p in sorted(dst.parse(dst.iso(x)) for x in probes):
                if p in seen:
                    continue
                seen.add(p)
                v["quiet"].append({"utc": dst.iso(p), "local": dst.api_to_local(dst.iso(p)), "start": start,
                                   "end": end, "quiet": dst.is_quiet(p, start, end), "why": f"{wname}; {nname}"})

    for y in YEARS:
        s, e = dst.dst_bounds(y)
        sd, ed = (s + dst.STD).date(), (e + dst.DAY).date()
        for daily, why in (("21:00", "9 PM bedtime"), ("20:30", "wind-down 30 minutes before bedtime"),
                           ("02:30", "reminder set inside the missing hour"), ("01:30", "reminder set inside the repeated hour"),
                           ("07:00", "morning reminder")):
            for day in (sd - dt.timedelta(days=1), sd, ed - dt.timedelta(days=1), ed):
                t = dst.at(day, "12:00") if daily in ("21:00", "20:30") else dst.at(day - dt.timedelta(days=1), "23:00")
                f1 = dst.next_fire(t, daily)
                f2 = dst.next_fire(f1, daily)
                v["next_fire"].append({"after": dst.iso(t), "daily": daily, "fire": dst.iso(f1),
                                       "fire_local": dst.api_to_local(dst.iso(f1)), "then": dst.iso(f2),
                                       "hours_between": round((f2 - f1).total_seconds() / 3600, 2), "why": why})
            # just after the second 1:30 must not fire again that night
        f = dst.next_fire(dst.at(ed, "01:30", "first"), "01:30")
        v["next_fire"].append({"after": dst.iso(dst.at(ed, "01:30", "first")), "daily": "01:30", "fire": dst.iso(f),
                               "fire_local": dst.api_to_local(dst.iso(f)), "then": dst.iso(dst.next_fire(f, "01:30")),
                               "hours_between": 24.0, "why": "fires once on the November day, not again at the second 1:30"})

    ramps = [("06:30", 30, "wake ramp"), ("21:00", 30, "bedtime dim ramp"),
             ("02:30", 45, "ramp ending 2:30"), ("01:30", 60, "ramp ending 1:30"),
             ("03:15", 90, "ramp ending 3:15")]
    for y in YEARS:
        s, e = dst.dst_bounds(y)
        for day in ((s + dst.STD).date(), (e + dst.DAY).date()):
            for end, minutes, why in ramps:
                stop = dst.at(day, end)
                begin = stop - minutes * M
                why_here = why
                k = dst.kind(dt.datetime.combine(day, dst.hhmm(end)))
                if k == "gap":
                    why_here += "; end time never shows on the clock that day"
                elif k == "twice":
                    why_here += "; end time shows twice that day"
                if dst.offset_at(begin) != dst.offset_at(stop):
                    why_here += "; runs across the clock change"
                for p in (begin, begin + minutes * M / 3, begin + minutes * M / 2, stop - M, stop):
                    p = dst.parse(dst.iso(p))
                    v["ramp"].append({"utc": dst.iso(p), "local": dst.api_to_local(dst.iso(p)), "day": day.isoformat(),
                                      "end": end, "minutes": minutes, "level": dst.ramp_level(p, day, end, minutes),
                                      "why": why_here})
    return v


def text():
    return json.dumps(build(), indent=1, sort_keys=False) + "\n"


if __name__ == "__main__":
    t = text()
    if "--check" in sys.argv:
        with open(OUT, encoding="utf-8") as f:
            same = f.read() == t
        print("vectors.json matches" if same else "vectors.json differs")
        sys.exit(0 if same else 1)
    with open(OUT, "w", encoding="utf-8", newline="\n") as f:
        f.write(t)
    v = build()
    print("wrote vectors.json: " + ", ".join(f"{k} {len(v[k])}" for k in v if isinstance(v[k], list) and k != "rules"))
