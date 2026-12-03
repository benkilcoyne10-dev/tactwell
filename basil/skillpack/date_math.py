SKILL = {
    "name": "date_math",
    "description": "Date arithmetic: days (and weekdays) between two dates, or the date some days, weeks or "
                   "weekdays from a date. Dates as YYYY-MM-DD; 'start' defaults to today.",
    "input_schema": {"type": "object", "properties": {
        "today": {"type": "string", "description": "today's date, YYYY-MM-DD (defaults to the PC's date)"},
        "start": {"type": "string"}, "end": {"type": "string"},
        "add_days": {"type": "integer"}, "add_weeks": {"type": "integer"}, "add_weekdays": {"type": "integer"}}},
    "uses_tools": [],
    "test_args": {"today": "2026-11-27", "end": "2027-01-05"},
}

import datetime


def _d(text):
    return datetime.date.fromisoformat(str(text)[:10])


def _say(day):
    return f"{day:%A}, {day:%B} {day.day}, {day.year}"


def run(args, tools):
    start = _d(args.get("start") or args.get("today") or datetime.date.today().isoformat())
    if args.get("end"):
        end = _d(args["end"])
        days = (end - start).days
        step = 1 if days >= 0 else -1
        weekdays = sum(1 for n in range(0, days, step) if (start + datetime.timedelta(days=n)).weekday() < 5)
        return {"days": days, "weekdays": abs(weekdays),
                "say": f"{abs(days)} days ({abs(weekdays)} weekdays) {'until' if days >= 0 else 'since'} {_say(end)}."}
    day = start + datetime.timedelta(days=int(args.get("add_days") or 0), weeks=int(args.get("add_weeks") or 0))
    left = int(args.get("add_weekdays") or 0)
    step = 1 if left >= 0 else -1
    while left:
        day += datetime.timedelta(days=step)
        if day.weekday() < 5:
            left -= step
    return {"date": day.isoformat(), "say": f"That's {_say(day)}."}
