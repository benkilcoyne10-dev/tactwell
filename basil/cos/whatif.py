"""What-if engine: two (or more) options side by side, from the user's own numbers (BACKLOG §23).

"Greenheck 2nd shift" against "YMCA plus coaching": for each option the user gives the hours, the pay, the shift, the
commute and any coaching hours, and Basil works out the same rows for every option: hours a week it takes,
income a month (arithmetic on his numbers, before taxes: facts, never advice), when he'd wake and go to bed,
how many training days fit, and the hours a week left for his missions next to what he actually put into them
this week. Plain code, no model call. Options are kept by name so "compare Greenheck and YMCA" works later.

Nothing here recommends: the card shows the numbers and the differences, and the choice stays the user's.
"""
from __future__ import annotations

import json
import re
from typing import Any

KEY = "whatif.options"
SLEEP_TARGET = 8.0  # hours
GET_READY_H = 0.75  # wake to out the door
WIND_DOWN_H = 1.0  # home to asleep
LIFE_H = 3.0  # meals, errands and the rest of a day, every day
TRAIN_H = 1.5  # one session with the drive
NUMBERS = ("work_hours_week", "work_days_week", "pay_per_hour", "monthly_income", "commute_min",
           "coaching_hours_week", "coaching_rate")


def _hm(text: str) -> float | None:
    m = re.fullmatch(r"\s*(\d{1,2})(?::(\d{2}))?\s*([ap]m?)?\s*", str(text or ""), re.I)
    if not m:
        return None
    h, mi, ap = int(m.group(1)), int(m.group(2) or 0), (m.group(3) or "").lower()
    if ap.startswith("p") and h < 12:
        h += 12
    if ap.startswith("a") and h == 12:
        h = 0
    return h + mi / 60 if h < 24 and mi < 60 else None


def shift_hours(shift: str) -> tuple[float, float] | None:
    """"14:30-23:00" or "2:30pm-11pm" → (start, end) in hours of the day; end may pass midnight."""
    parts = re.split(r"\s*(?:-|–|to)\s*", str(shift or "").strip(), maxsplit=1)
    if len(parts) != 2:
        return None
    a, b = _hm(parts[0]), _hm(parts[1])
    return (a, b) if a is not None and b is not None else None


def clock(h: float) -> str:
    h %= 24
    hh, mm = int(h), int(round((h - int(h)) * 60))
    if mm == 60:
        hh, mm = (hh + 1) % 24, 0
    return f"{(hh % 12) or 12}:{mm:02d} {'AM' if hh < 12 else 'PM'}"


def clean(option: dict[str, Any]) -> dict[str, Any]:
    """Keep only what the engine reads, numbers as numbers. Raises ValueError on a nonsense number."""
    out: dict[str, Any] = {"name": str(option.get("name") or "").strip()[:60]}
    if not out["name"]:
        raise ValueError("each option needs a name")
    for k in NUMBERS:
        v = option.get(k)
        if v in (None, ""):
            continue
        n = float(v)
        if n < 0 or (k == "work_days_week" and n > 7) or (k.endswith("hours_week") and n > 100):
            raise ValueError(f"{k} doesn't look right: {v}")
        out[k] = n
    if option.get("shift"):
        if shift_hours(str(option["shift"])) is None:
            raise ValueError(f"shift should look like 14:30-23:00, got {option['shift']!r}")
        out["shift"] = str(option["shift"])
    return out


def figure(option: dict[str, Any], mission_hours_now: float | None = None,
           sleep_target: float = SLEEP_TARGET) -> dict[str, Any]:
    """The numbers for one option. ``sleep_target`` is the user's usual night when his Garmin has enough real nights,
    else the 8-hour default."""
    SLEEP_TARGET = sleep_target  # noqa: N806  # shadows the module default for this option's arithmetic
    o = clean(option)
    work = o.get("work_hours_week", 0.0)
    days = o.get("work_days_week", 5.0 if work else 0.0)
    commute_h = o.get("commute_min", 0.0) / 60
    coaching = o.get("coaching_hours_week", 0.0)
    committed = work + 2 * commute_h * days + coaching
    income = o.get("monthly_income")
    if income is None and (o.get("pay_per_hour") or o.get("coaching_rate")):
        income = (work * o.get("pay_per_hour", 0.0) + coaching * o.get("coaching_rate", 0.0)) * 52 / 12
    sleep, wake, bed = SLEEP_TARGET, None, None
    day_len = work / days if days else 0.0
    span = shift_hours(o.get("shift", ""))
    if span:
        start, end = span
        length = (end - start) % 24 or 24
        day_len = length
        wake = start - commute_h - GET_READY_H
        bed = start + length + commute_h + WIND_DOWN_H
        gap = (wake - bed) % 24  # home and wound down → the next day's wake-up
        sleep = min(SLEEP_TARGET, gap)
        if gap >= SLEEP_TARGET:  # room to spare: he'd sleep the 8 hours right before the wake-up
            bed = wake - SLEEP_TARGET
    work_day_free = 24 - sleep - day_len - 2 * commute_h - LIFE_H
    train_days = int(7 - days) + (int(days) if work_day_free >= TRAIN_H + 1 else 0)
    free = 7 * 24 - 7 * sleep - committed - 7 * LIFE_H
    out: dict[str, Any] = {
        "name": o["name"],
        "hours_week": round(committed, 1),
        "income_month": round(income) if income is not None else None,
        "sleep_hours": round(sleep, 1),
        "wake": clock(wake) if wake is not None else None,
        "bed": clock(bed) if bed is not None else None,
        "training_days": min(7, train_days),
        "free_hours_week": round(max(0.0, free), 1),
        "coaching_hours_week": round(coaching, 1),
    }
    if mission_hours_now is not None:
        out["missions_this_week"] = round(mission_hours_now, 1)
    return out


ROWS = (("hours_week", "Hours a week it takes", "h"), ("income_month", "Income a month, before taxes", "$"),
        ("sleep_hours", "Sleep a night", "h"), ("wake", "Up by", ""), ("bed", "In bed by", ""),
        ("training_days", "Training days that fit", ""), ("coaching_hours_week", "Coaching hours", "h"),
        ("free_hours_week", "Hours a week left for missions", "h"))


def sleep_basis(usual: float | None, nights: int) -> dict[str, Any]:
    """Which night the sleep rows aim at: his usual from real Garmin nights, or the 8-hour default (and why)."""
    if usual is None:
        return {"target": SLEEP_TARGET, "from_garmin": False,
                "label": f"an {SLEEP_TARGET:g}-hour night (only {nights} real Garmin nights in the last four weeks; "
                         f"your own usual takes over at 7)"}
    return {"target": round(usual, 1), "from_garmin": True,
            "label": f"your usual {usual:.1f} h (the median of {nights} real Garmin nights, last four weeks)"}


def compare(options: list[dict[str, Any]], mission_hours_now: float | None = None,
            basis: dict[str, Any] | None = None) -> dict[str, Any]:
    """Every option's numbers, the side-by-side rows, and the differences as plain facts (never a pick)."""
    if len(options) < 2:
        raise ValueError("give at least two options to compare")
    basis = basis or sleep_basis(None, 0)
    target = float(basis["target"])
    figs = [figure(o, mission_hours_now, target) for o in options]
    rows = []
    for key, label, unit in ROWS:
        vals = [f.get(key) for f in figs]
        if all(v in (None, 0, 0.0) for v in vals) and key in ("income_month", "coaching_hours_week", "wake", "bed"):
            continue
        rows.append({"key": key, "label": label, "unit": unit, "values": vals})
    a, b = figs[0], figs[1]
    facts = []
    for key, label, unit in ROWS:
        x, y = a.get(key), b.get(key)
        if not isinstance(x, (int, float)) or not isinstance(y, (int, float)) or x == y:
            continue
        hi, lo = (a, b) if x > y else (b, a)
        d = abs(x - y)
        amount = f"${d:,.0f}" if unit == "$" else f"{d:g} h" if unit == "h" else f"{d:g}"
        facts.append(f"{hi['name']}: {amount} more {label[0].lower() + label[1:]} than {lo['name']}.")
    if mission_hours_now is not None:
        for f in figs:
            if f["free_hours_week"] < mission_hours_now:
                facts.append(f"{f['name']} leaves {f['free_hours_week']:g} h a week, less than the "
                             f"{mission_hours_now:g} h you put into missions this week.")
    for f in figs:
        short = round(target - f["sleep_hours"], 1)
        if short >= 0.25:
            whose = "your usual" if basis.get("from_garmin") else "the"
            facts.append(f"{f['name']} leaves {f['sleep_hours']:g} h for sleep on work nights, {short:g} h under "
                         f"{whose} {target:g} h.")
    return {"options": figs, "rows": rows, "facts": facts, "sleep_basis": basis["label"],
            "note": f"From your numbers; income is before taxes; sleep aims at {basis['label']}. The choice is yours."}


class WhatIf:
    def __init__(self, db: Any, missionhours: Any = None, clock: Any = None) -> None:
        self.db = db
        self.missionhours = missionhours
        self.clock = clock

    def sleep_basis(self) -> dict[str, Any]:
        """The user's usual night from his real Garmin nights (bedtime.usual_sleep), else the 8-hour default."""
        if self.clock is None:
            return sleep_basis(None, 0)
        from .bedtime import usual_sleep

        try:
            usual, nights = usual_sleep(self.db, self.clock.now().date())
        except Exception:  # noqa: BLE001  # no health table yet
            return sleep_basis(None, 0)
        return sleep_basis(usual, nights)

    def saved(self) -> dict[str, dict[str, Any]]:
        try:
            data = json.loads(self.db.get_setting(KEY, "{}") or "{}")
        except json.JSONDecodeError:
            data = {}
        return data if isinstance(data, dict) else {}

    def save(self, option: dict[str, Any]) -> dict[str, Any]:
        o = clean(option)
        rows = self.saved()
        rows[o["name"].lower()] = o
        self.db.set_setting(KEY, json.dumps(dict(list(rows.items())[-20:])))
        return o

    def forget(self, name: str) -> bool:
        rows = self.saved()
        gone = rows.pop(str(name).lower().strip(), None) is not None
        self.db.set_setting(KEY, json.dumps(rows))
        return gone

    def resolve(self, items: list[Any]) -> list[dict[str, Any]]:
        """Names of saved options or full options, in order."""
        saved = self.saved()
        out = []
        for it in items:
            if isinstance(it, str):
                hit = saved.get(it.lower().strip()) or next((v for k, v in saved.items() if it.lower().strip() in k), None)
                if hit is None:
                    raise ValueError(f"no saved option called {it!r}; saved: {', '.join(v['name'] for v in saved.values()) or 'none'}")
                out.append(hit)
            else:
                out.append(it)
        return out

    async def mission_hours(self) -> float | None:
        if self.missionhours is None:
            return None
        try:
            week = await self.missionhours.week()
        except Exception:  # noqa: BLE001
            return None
        total = week.get("total_min")
        if total is None:
            total = sum(int(m.get("minutes") or 0) for m in week.get("missions") or [])
        return round(float(total) / 60, 1)

    async def compare(self, items: list[Any]) -> dict[str, Any]:
        return compare(self.resolve(items), await self.mission_hours(), self.sleep_basis())

    def sliders(self, times: float, rate: float | None = None) -> dict[str, Any]:
        """The what-if card's two sliders as ready lines: every mission at ``times`` the pace and, when a price is
        given, each saved option's coaching income at that price. Raises ValueError on a nonsense number."""
        if rate is not None and not 0 <= rate <= 1000:  # also false for NaN
            raise ValueError("the price is between $0 and $1,000 an hour")
        lines: list[str] = []
        if self.missionhours is not None:
            lines = [f"{m['name']}: {m['then']}" for m in self.missionhours.missions.at_pace(times)["missions"]]
        if rate is not None:
            priced = [o for o in self.saved().values() if o.get("coaching_hours_week")]
            for o in priced:
                hours = o["coaching_hours_week"]
                lines.append(f"{o['name']}: ${hours * rate * 52 / 12:,.0f} a month from {hours:g} coaching hours a "
                             f"week at ${rate:g}/h, before taxes")
            if not priced:
                lines.append("No saved option has coaching hours, so the price changes nothing yet.")
        return {"lines": lines}


def register_whatif_tools(registry: Any, engine: WhatIf) -> None:
    from ..skills.registry import Tool, obj_schema

    option = {"type": "object", "description": "an option in the user's numbers",
              "properties": {"name": {"type": "string"}, "work_hours_week": {"type": "number"},
                             "work_days_week": {"type": "number"}, "pay_per_hour": {"type": "number"},
                             "monthly_income": {"type": "number"}, "commute_min": {"type": "number",
                                                                                   "description": "one way"},
                             "shift": {"type": "string", "description": "like 14:30-23:00"},
                             "coaching_hours_week": {"type": "number"}, "coaching_rate": {"type": "number"}},
              "required": ["name"]}

    async def what_if(a: dict[str, Any], c: Any) -> Any:
        action = str(a.get("action") or "compare")
        if action == "save":
            return {"saved": engine.save(a.get("option") or {})}
        if action == "forget":
            return {"forgot": engine.forget(str(a.get("name") or ""))}
        if action == "list":
            return {"saved": list(engine.saved().values())}
        if action == "time":
            if engine.missionhours is None:
                return {"error": "missions aren't available"}
            try:
                return engine.missionhours.missions.at_pace(float(a.get("times")))
            except (TypeError, ValueError) as exc:
                return {"error": str(exc) if a.get("times") is not None else "say how many times the pace, like 1.5"}
        items = list(a.get("names") or []) + list(a.get("options") or [])
        if len(items) < 2:
            items = list(engine.saved().values())
        return await engine.compare(items)

    registry.register(Tool(
        "what_if", "Compare life options side by side from the user's own numbers (\"Greenheck 2nd shift\" vs \"YMCA plus "
                   "coaching\"): hours a week, income a month before taxes, wake and bed times, training days that "
                   "fit, hours left for missions vs this week's. Facts only, never a recommendation or financial "
                   "advice. action: compare (names of saved options and/or options), save (option), list, forget (name), "
                   "time (times: every mission's projection if he put that multiple of the time in, e.g. 1.5 or 0.5).",
        obj_schema({"action": {"type": "string", "enum": ["compare", "save", "list", "forget", "time"]},
                    "times": {"type": "number", "minimum": 0, "maximum": 5},
                    "names": {"type": "array", "items": {"type": "string"}},
                    "options": {"type": "array", "items": option}, "option": option, "name": {"type": "string"}}),
        what_if, category="info", timeout_s=30))
