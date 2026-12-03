SKILL = {
    "name": "lift_trend",
    "description": "Is a lift going up? Reads the user's lift log for one exercise, estimates his one-rep max for each "
                   "session (best set, Epley and Brzycki averaged), and says the change over those sessions.",
    "input_schema": {"type": "object", "properties": {
        "exercise": {"type": "string"},
        "sessions": {"type": "integer", "minimum": 2, "maximum": 30}},
        "required": ["exercise"]},
    "uses_tools": ["lift_history"],
    "test_args": {"exercise": "bench press", "sessions": 8},
}

import re

SET = re.compile(r"(\d+(?:\.\d+)?)\s*[x×]\s*(\d+)")


def _e1rm(weight, reps):
    if reps <= 1:
        return weight
    reps = min(reps, 12)
    return (weight * (1 + reps / 30) + weight * 36 / (37 - reps)) / 2


def run(args, tools):
    data = tools.call("lift_history", exercise=args["exercise"], limit=int(args.get("sessions") or 8))
    points = []
    for session in reversed(data.get("sessions") or []):  # the log comes newest first
        best = 0.0
        for text in session.get("sets") or []:
            m = SET.search(str(text))
            if m:
                best = max(best, _e1rm(float(m.group(1)), int(m.group(2))))
        if best:
            points.append({"day": session["day"], "e1rm": round(best, 1)})
    name = data.get("exercise") or args["exercise"]
    if len(points) < 2:
        return {"exercise": name, "points": points,
                "say": f"There aren't enough weighted {name} sessions in the log to see a trend yet."}
    first, last = points[0], points[-1]
    change = last["e1rm"] - first["e1rm"]
    pct = 100 * change / first["e1rm"]
    best = max(points, key=lambda p: p["e1rm"])
    direction = "up" if change >= 1 else "down" if change <= -1 else "flat"
    moved = f"{direction} {abs(change):.0f} lb ({pct:+.0f}%)" if direction != "flat" else "flat"
    say = (f"{name[:1].upper()}{name[1:]}: estimated max {moved} over {len(points)} sessions "
           f"({first['day']} to {last['day']}), now about {last['e1rm']:.0f} lb.")
    if best["e1rm"] > last["e1rm"]:
        say += f" Your best was about {best['e1rm']:.0f} on {best['day']}."
    return {"exercise": name, "points": points, "change": round(change, 1), "say": say}
