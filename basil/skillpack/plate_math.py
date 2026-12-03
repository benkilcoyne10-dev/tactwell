SKILL = {
    "name": "plate_math",
    "description": "Barbell loading: which plates go on each side for a target weight (lb or kg), with the bar's "
                   "own weight and the plates actually in the gym. Use for 'what do I load for 225?'.",
    "input_schema": {"type": "object", "properties": {
        "target": {"type": "number", "description": "total weight wanted on the bar, bar included"},
        "unit": {"type": "string", "enum": ["lb", "kg"]},
        "bar": {"type": "number", "description": "bar weight; 45 lb or 20 kg if not given"},
        "plates": {"type": "array", "items": {"type": "number"}, "description": "plate sizes on hand, per pair"}},
        "required": ["target"]},
    "uses_tools": [],
    "test_args": {"target": 225, "unit": "lb"},
}

LB_PLATES = [45, 35, 25, 10, 5, 2.5]
KG_PLATES = [25, 20, 15, 10, 5, 2.5, 1.25]


def run(args, tools):
    unit = args.get("unit") or "lb"
    bar = float(args.get("bar") or (45 if unit == "lb" else 20))
    plates = sorted((float(p) for p in (args.get("plates") or (LB_PLATES if unit == "lb" else KG_PLATES))), reverse=True)
    target = float(args["target"])
    if target < bar:
        return {"ok": False, "say": f"{target:g} {unit} is less than the {bar:g} {unit} bar on its own."}
    per_side = (target - bar) / 2
    left, used = per_side, []
    for p in plates:
        while left + 1e-9 >= p:
            used.append(p)
            left -= p
    loaded = bar + 2 * sum(used)
    side = " + ".join(f"{p:g}" for p in used) or "nothing"
    say = f"{side} on each side" + ("" if abs(loaded - target) < 1e-6 else
                                       f" makes {loaded:g} {unit}, the closest under {target:g} with these plates")
    return {"ok": True, "per_side": used, "loaded": loaded, "unit": unit, "say": say + "."}
