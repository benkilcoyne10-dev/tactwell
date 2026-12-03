SKILL = {
    "name": "one_rep_max",
    "description": "Estimated one-rep max from a set (weight x reps), averaging the Epley and Brzycki formulas, "
                   "with a working-weight chart (60 to 95 percent, rounded to the nearest 5 lb or 2.5 kg).",
    "input_schema": {"type": "object", "properties": {
        "weight": {"type": "number"}, "reps": {"type": "integer", "minimum": 1, "maximum": 12},
        "unit": {"type": "string", "enum": ["lb", "kg"]}}, "required": ["weight", "reps"]},
    "uses_tools": [],
    "test_args": {"weight": 225, "reps": 5, "unit": "lb"},
}


def run(args, tools):
    weight, reps = float(args["weight"]), int(args["reps"])
    unit = args.get("unit") or "lb"
    if reps == 1:
        e1rm = weight
    else:
        epley = weight * (1 + reps / 30)
        brzycki = weight * 36 / (37 - reps)
        e1rm = (epley + brzycki) / 2
    step = 5 if unit == "lb" else 2.5
    chart = {f"{p}%": round(e1rm * p / 100 / step) * step for p in (60, 65, 70, 75, 80, 85, 90, 95)}
    best = round(e1rm / step) * step
    return {"e1rm": round(e1rm, 1), "unit": unit, "chart": chart,
            "say": f"About {best:g} {unit} for one rep (from {weight:g} x {reps}). 80% is {chart['80%']:g}, "
                   f"85% is {chart['85%']:g}, 90% is {chart['90%']:g}."}
