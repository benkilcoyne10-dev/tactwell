SKILL = {
    "name": "macro_targets",
    "description": "Daily calories and protein, fat and carbs for a goal (cut, maintain, bulk), from weight, height, "
                   "age, sex and activity (Mifflin-St Jeor). An estimate, not medical advice.",
    "input_schema": {"type": "object", "properties": {
        "weight_lb": {"type": "number"}, "height_in": {"type": "number"}, "age": {"type": "integer"},
        "sex": {"type": "string", "enum": ["male", "female"]},
        "activity": {"type": "string", "enum": ["sedentary", "light", "moderate", "very", "athlete"]},
        "goal": {"type": "string", "enum": ["cut", "maintain", "bulk"]}},
        "required": ["weight_lb", "height_in", "age", "sex"]},
    "uses_tools": [],
    "test_args": {"weight_lb": 190, "height_in": 71, "age": 32, "sex": "male", "activity": "moderate", "goal": "cut"},
}

ACTIVITY = {"sedentary": 1.2, "light": 1.375, "moderate": 1.55, "very": 1.725, "athlete": 1.9}
GOAL = {"cut": -500, "maintain": 0, "bulk": 300}


def run(args, tools):
    kg = float(args["weight_lb"]) * 0.453592
    cm = float(args["height_in"]) * 2.54
    bmr = 10 * kg + 6.25 * cm - 5 * int(args["age"]) + (5 if args["sex"] == "male" else -161)
    goal = args.get("goal") or "maintain"
    calories = round((bmr * ACTIVITY[args.get("activity") or "moderate"] + GOAL[goal]) / 10) * 10
    protein = round(float(args["weight_lb"]) * (1.0 if goal == "cut" else 0.8))  # grams: higher on a cut
    fat = round(calories * 0.27 / 9)
    carbs = max(0, round((calories - protein * 4 - fat * 9) / 4))
    return {"calories": calories, "protein_g": protein, "fat_g": fat, "carbs_g": carbs, "goal": goal,
            "say": f"About {calories} calories a day to {goal}: {protein} g protein, {fat} g fat, {carbs} g carbs. "
                   "A starting point: adjust by the scale over two weeks."}
