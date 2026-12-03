SKILL = {
    "name": "va_combined_rating",
    "description": "VA combined disability rating from individual ratings, by the VA's whole-person method "
                   "(38 CFR 4.25), with the bilateral factor (4.26) when ratings affect both arms or both legs. "
                   "The math only: the VA decides the actual rating.",
    "input_schema": {"type": "object", "properties": {
        "ratings": {"type": "array", "items": {"type": "integer", "minimum": 0, "maximum": 100}},
        "bilateral": {"type": "array", "items": {"type": "integer", "minimum": 0, "maximum": 100},
                      "description": "the ratings (also listed in ratings) for paired arms or legs"}},
        "required": ["ratings"]},
    "uses_tools": [],
    "test_args": {"ratings": [50, 30, 10]},
}


def _combine(values):
    # Table I works in whole numbers: each step adds the rating's share of what's left, rounded (.5 up).
    combined = 0
    for r in sorted(values, reverse=True):
        combined = (combined * 100 + (100 - combined) * r + 50) // 100
    return combined


def run(args, tools):
    ratings = [int(r) for r in args["ratings"] if int(r) > 0]
    pair = [int(r) for r in (args.get("bilateral") or []) if int(r) > 0]
    parts = list(ratings)
    if len(pair) >= 2:  # one paired limb alone gets no bilateral factor
        for r in pair:
            if r in parts:
                parts.remove(r)
        joint = _combine(pair)
        parts.append((joint * 11 + 5) // 10)  # the bilateral factor adds 10% of the combined value (.5 up)
    exact = _combine(parts) if parts else 0
    official = int((exact + 5) // 10 * 10) if exact else 0  # to the nearest 10, a 5 rounds up
    return {"combined_exact": exact, "combined": official,
            "say": f"Those combine to {exact}%, which the VA rounds to {official}%."
                   + (" That includes the bilateral factor." if len(pair) >= 2 else "")}
