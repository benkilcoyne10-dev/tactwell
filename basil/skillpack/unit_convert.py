SKILL = {
    "name": "unit_convert",
    "description": "Convert everyday units exactly: lb/kg, oz/g, mi/km, ft/m, in/cm, F/C, gal/L, cups/ml, mph/kph.",
    "input_schema": {"type": "object", "properties": {
        "value": {"type": "number"}, "from_unit": {"type": "string"}, "to_unit": {"type": "string"}},
        "required": ["value", "from_unit", "to_unit"]},
    "uses_tools": [],
    "test_args": {"value": 100, "from_unit": "kg", "to_unit": "lb"},
}

FACTORS = {  # to a base unit per dimension
    "mass": {"kg": 1.0, "g": 0.001, "lb": 0.45359237, "oz": 0.028349523125},
    "length": {"m": 1.0, "km": 1000.0, "cm": 0.01, "mm": 0.001, "mi": 1609.344, "ft": 0.3048, "in": 0.0254, "yd": 0.9144},
    "volume": {"l": 1.0, "ml": 0.001, "gal": 3.785411784, "qt": 0.946352946, "pt": 0.473176473, "cup": 0.2365882365, "floz": 0.0295735295625,
               "tbsp": 0.01478676478125, "tsp": 0.00492892159375},
    "speed": {"kph": 1.0, "mph": 1.609344},
}
ALIASES = {"kilograms": "kg", "kilos": "kg", "pounds": "lb", "lbs": "lb", "grams": "g", "ounces": "oz",
           "miles": "mi", "kilometers": "km", "meters": "m", "feet": "ft", "foot": "ft", "inches": "in",
           "centimeters": "cm", "cups": "cup", "liters": "l", "litres": "l", "gallons": "gal", "quarts": "qt", "pints": "pt", "pint": "pt",
           "f": "f", "fahrenheit": "f", "c": "c", "celsius": "c", "km/h": "kph", "mi/h": "mph"}


def _u(text):
    t = str(text).strip().lower().rstrip(".")
    return ALIASES.get(t, t)


def run(args, tools):
    value, a, b = float(args["value"]), _u(args["from_unit"]), _u(args["to_unit"])
    if {a, b} <= {"f", "c"}:
        out = value * 9 / 5 + 32 if a == "c" and b == "f" else (value - 32) * 5 / 9 if a == "f" and b == "c" else value
    else:
        dim = next((d for d, units in FACTORS.items() if a in units and b in units), None)
        if dim is None:
            return {"ok": False, "say": f"I can't convert {args['from_unit']} to {args['to_unit']}."}
        out = value * FACTORS[dim][a] / FACTORS[dim][b]
    nice = round(out, 2) if abs(out) < 1000 else round(out, 1)
    return {"ok": True, "value": nice, "say": f"{value:g} {args['from_unit']} is {nice:g} {args['to_unit']}."}
