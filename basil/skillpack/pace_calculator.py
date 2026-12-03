SKILL = {
    "name": "pace_calculator",
    "description": "Running or rowing pace: give any two of distance, time and pace (per mile or km) and get the "
                   "third, plus 5K, 10K, half and full marathon times at that pace.",
    "input_schema": {"type": "object", "properties": {
        "distance": {"type": "number"}, "unit": {"type": "string", "enum": ["mi", "km"]},
        "time": {"type": "string", "description": "h:mm:ss or mm:ss"},
        "pace": {"type": "string", "description": "mm:ss per unit"}}},
    "uses_tools": [],
    "test_args": {"distance": 3.1, "unit": "mi", "time": "27:30"},
}

KM_PER_MI = 1.609344
RACES = {"5K": 5.0, "10K": 10.0, "half": 21.0975, "marathon": 42.195}


def _secs(text):
    parts = [float(p) for p in str(text).split(":")]
    total = 0.0
    for p in parts:
        total = total * 60 + p
    return total


def _clock(seconds):
    s = int(round(seconds))
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    return f"{h}:{m:02d}:{sec:02d}" if h else f"{m}:{sec:02d}"


def run(args, tools):
    unit = args.get("unit") or "mi"
    dist = float(args["distance"]) if args.get("distance") else None
    time = _secs(args["time"]) if args.get("time") else None
    pace = _secs(args["pace"]) if args.get("pace") else None
    if pace is None and dist and time:
        pace = time / dist
    elif time is None and dist and pace:
        time = pace * dist
    elif dist is None and time and pace:
        dist = time / pace
    if not (dist and time and pace):
        return {"ok": False, "say": "Give me two of distance, time and pace."}
    per_km = pace if unit == "km" else pace / KM_PER_MI
    races = {k: _clock(per_km * v) for k, v in RACES.items()}
    return {"ok": True, "pace": _clock(pace), "time": _clock(time), "distance": round(dist, 2), "unit": unit,
            "races": races, "say": f"{_clock(pace)} per {unit} over {round(dist, 2):g} {unit} in {_clock(time)}. "
                                   f"At that pace: 5K {races['5K']}, 10K {races['10K']}, half {races['half']}."}
