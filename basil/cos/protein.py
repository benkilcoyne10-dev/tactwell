"""Protein pacing: on a day the user trained, how far his logged protein is from his own target while dinner is left.

The target is only ever the user's ("my protein target is 180 grams"); without one nothing is said. The unasked line
needs a real session logged today, protein numbers on every food item logged today, and no food logged from
dinner time on, so a gap is never read into a day Basil only half knows.
"""
from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any, Callable

KEY = "protein_target_g"
LOW, HIGH = 40, 400  # grams a day; outside this it isn't a target
GAP_G = 20
FROM_HOUR, TO_HOUR = 15, 21
DINNER = "17:00"
_SET = re.compile(r"^(?:set )?my (?:daily )?protein (?:target|goal) (?:is |to |at )?(?P<g>\d{2,3})\s?(?:g|grams?)?"
                  r"(?: a day| per day)?$", re.I)
_ASK = re.compile(r"^(?:how(?:'?s| is) my protein(?: today| looking)?|how much protein (?:do i have left|have i had)"
                  r"(?: today)?|what(?:'?s| is) my protein (?:today|target|goal))$", re.I)


def _dinner(when: Any) -> bool:
    """A food row's free-text time says dinner: the word, or a clock time from DINNER on ("18:30", "6 PM")."""
    text = str(when or "").strip().lower()
    if "dinner" in text or "supper" in text:
        return True
    m = re.match(r"(\d{1,2})(?::(\d{2}))?\s*([ap])?\.?m?\b", text) or re.search(r"t(\d{2}):(\d{2})()", text)
    if not m or not (m[2] or m[3]):
        return False
    hour = int(m[1]) % 12 + (12 if m[3] == "p" else 0) if m[3] else int(m[1])
    return f"{hour:02d}:{int(m[2] or 0):02d}" >= DINNER


class ProteinPace:
    def __init__(self, db: Any, clock: Any, training_days: Callable[[date, date], set[str]]) -> None:
        self.undo: Any = None  # set by the app
        self.db = db
        self.clock = clock
        self.training_days = training_days

    def target(self) -> int | None:
        value = self.db.get_setting(KEY)
        return int(value) if value else None

    def today(self, day: date) -> dict[str, Any]:
        rows = self.db.query("SELECT time, protein_g FROM food_log WHERE date=?", (day.isoformat(),))
        return {"items": len(rows),
                "grams": round(sum(r["protein_g"] or 0 for r in rows)),
                "unknown": sum(1 for r in rows if r["protein_g"] is None),
                "dinner": any(_dinner(r["time"]) for r in rows)}

    def heads_up(self, now: datetime) -> list[dict[str, Any]]:
        target = self.target()
        if target is None or not FROM_HOUR <= now.hour < TO_HOUR:
            return []
        day = now.date()
        food = self.today(day)
        short = target - food["grams"]
        if not food["items"] or food["unknown"] or food["dinner"] or short < GAP_G:
            return []
        if day.isoformat() not in self.training_days(day, day):
            return []
        text = (f"Training day: {short} g of protein short with dinner left "
                f"({food['grams']} of your {target} g logged)")
        return [{"key": f"protein:{day}", "kind": "health", "icon": "health", "tone": "info", "text": text,
                 "rank": 5, "urgent": False}]

    def spoken(self) -> str:
        target = self.target()
        food = self.today(self.clock.now().date())
        if not food["items"]:
            logged = "No food is logged today."
        else:
            logged = f"{food['grams']} g of protein logged today"
            if target is not None:
                left = target - food["grams"]
                logged += f", {left} g short of your {target}" if left > 0 else f", at or over your {target}"
            logged += "."
            if food["unknown"]:
                n = food["unknown"]
                logged += f" {n} item{'s have' if n != 1 else ' has'} no protein number."
        if target is None:
            logged += " You haven't given me a target: say \"my protein target is\" and the grams."
        elif not food["items"]:
            logged += f" Your target is {target} g."
        return logged

    async def instant(self, text: str, person: bool) -> tuple[str, str] | None:
        if not person:
            return None
        t = text.strip().rstrip("?.! ")
        if m := _SET.match(t):
            grams = int(m.group("g"))
            if not LOW <= grams <= HIGH:
                return f"A daily target should be between {LOW} and {HIGH} grams, so I left it as it was.", "protein"
            old = self.db.get_setting(KEY)
            self.db.set_setting(KEY, str(grams))
            if self.undo is not None:
                await self.undo.record_setting(KEY, old, f"protein target of {grams} grams")
            return f"Protein target set: {grams} grams a day.", "protein"
        if _ASK.match(t):
            return self.spoken(), "protein"
        return None
