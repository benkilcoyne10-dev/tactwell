"""Gift timing radar: for a birthday on the user's people list, the last day an order still arrives in time.

How long shipping takes is measured, not guessed: the days from when Basil first saw an order or shipping email
to the day the carrier said delivered, across the user's own packages (the median, per store once a store has three
deliveries). Until Basil has timed three of the user's deliveries, it uses a plain one-week assumption and says so.

The order-by date is the birthday minus that shipping time minus one spare day, so it lands the day before.
It speaks up only in the five days before the order-by date ("order by Thu for Sam's birthday Mar 14"), and
once that date has passed while the birthday hasn't, it says an order today would land after it: both things
The user can't easily see. Nothing once he's marked a gift given for that birthday. Never buys anything.
"""
from __future__ import annotations

import logging
import statistics
from datetime import date, datetime, timedelta
from typing import Any

log = logging.getLogger(__name__)

ASSUMED_DAYS = 7
MIN_SAMPLES = 3
SPARE_DAYS = 1
LOOK_AHEAD = 45  # birthdays this far out get an order-by date
SPEAK_BEFORE = 5  # days before the order-by date it shows on Today


def _store(sender: str) -> str:
    s = (sender or "").split("<")[0].strip().strip('"').lower()
    return s.split(".")[0].split(" ")[0] if s else ""


class ShippingTimes:
    def __init__(self, db: Any) -> None:
        self.db = db

    def samples(self) -> list[tuple[str, int]]:
        try:
            rows = self.db.query("SELECT sender, first_seen, delivered_on FROM packages WHERE delivered_on IS NOT NULL "
                                 "AND delivered_on != '' AND first_seen IS NOT NULL AND first_seen != ''")
        except Exception:  # noqa: BLE001
            return []  # packages never ran
        out = []
        for r in rows:
            try:
                start = datetime.fromisoformat(str(r["first_seen"])).date()
                end = date.fromisoformat(str(r["delivered_on"])[:10])
            except ValueError:
                continue
            days = (end - start).days
            if 0 <= days <= 30:
                out.append((_store(str(r.get("sender") or "")), days))
        return out

    def typical(self, store: str = "") -> dict[str, Any]:
        all_ = self.samples()
        own = [d for s, d in all_ if store and s == _store(store)]
        if len(own) >= MIN_SAMPLES:
            return {"days": int(round(statistics.median(own))), "samples": len(own), "basis": "measured",
                    "store": store}
        days = [d for _, d in all_]
        if len(days) >= MIN_SAMPLES:
            return {"days": int(round(statistics.median(days))), "samples": len(days), "basis": "measured", "store": ""}
        return {"days": ASSUMED_DAYS, "samples": len(days), "basis": "assumed", "store": ""}


class GiftRadar:
    def __init__(self, people: Any, db: Any, clock: Any) -> None:
        self.people = people
        self.clock = clock
        self.shipping = ShippingTimes(db)

    @staticmethod
    def _given_for(card: dict[str, Any], birthday: date) -> bool:
        for g in card.get("given") or []:
            try:
                if birthday - timedelta(days=LOOK_AHEAD) <= date.fromisoformat(str(g.get("day"))) <= birthday:
                    return True
            except ValueError:
                continue
        return False

    def plan(self) -> list[dict[str, Any]]:
        """Every birthday in the next 45 days with its order-by date and how the shipping time was worked out."""
        today = self.clock.now().date()
        ship = self.shipping.typical()
        out = []
        for c in self.people.list():
            left = c.get("birthday_in")
            if left is None or left > LOOK_AHEAD or not c.get("next_birthday"):
                continue
            bday = date.fromisoformat(c["next_birthday"])
            order_by = bday - timedelta(days=ship["days"] + SPARE_DAYS)
            out.append({"person": c["name"], "id": c["id"], "birthday": bday.isoformat(), "birthday_in": left,
                        "order_by": order_by.isoformat(), "order_in": (order_by - today).days,
                        "shipping_days": ship["days"], "basis": ship["basis"], "samples": ship["samples"],
                        "gift_ideas": len(c.get("gifts") or []), "handled": self._given_for(c, bday),
                        "lands_if_ordered_today": (today + timedelta(days=ship["days"])).isoformat()})
        return sorted(out, key=lambda p: p["order_by"])

    @staticmethod
    def _ship_words(p: dict[str, Any]) -> str:
        if p["basis"] == "measured":
            return f"your deliveries take {p['shipping_days']} days (median of {p['samples']})"
        return "assuming a week's shipping until Basil has timed 3 of your deliveries"

    def heads_up(self) -> list[dict[str, Any]]:
        out = []
        for p in self.plan():
            if p["handled"] or p["birthday_in"] == 0:
                continue
            bday = date.fromisoformat(p["birthday"])
            bday_s = f"{bday:%a %b} {bday.day}"
            if 0 <= p["order_in"] <= SPEAK_BEFORE:
                by = date.fromisoformat(p["order_by"])
                when = "today" if p["order_in"] == 0 else f"{by:%a %b} {by.day}"
                ideas = f"; {p['gift_ideas']} idea{'s' if p['gift_ideas'] != 1 else ''} saved" if p["gift_ideas"] else ""
                text = f"Order by {when} for {p['person']}'s birthday ({bday_s}): {self._ship_words(p)}{ideas}"
                out.append({"key": f"gift:{p['id']}:{p['birthday']}", "kind": "gift", "icon": "spark", "tone": "",
                            "text": text, "rank": 5 if p["order_in"] <= 1 else 7, "urgent": False})
            elif p["order_in"] < 0:
                lands = date.fromisoformat(p["lands_if_ordered_today"])
                text = (f"A shipped gift ordered today lands about {lands:%a %b} {lands.day}, after {p['person']}'s "
                        f"birthday ({bday_s}): {self._ship_words(p)}")
                out.append({"key": f"gift:{p['id']}:{p['birthday']}:late", "kind": "gift", "icon": "spark",
                            "tone": "", "text": text, "rank": 6, "urgent": False})
        return out

    def by_person(self) -> dict[int, dict[str, Any]]:
        return {p["id"]: {k: p[k] for k in ("order_by", "order_in", "shipping_days", "basis", "handled")}
                for p in self.plan()}


def register_gift_tools(registry: Any, radar: GiftRadar) -> None:
    from ..skills.registry import Tool, obj_schema

    async def timing(a: dict[str, Any], c: Any) -> Any:
        return {"birthdays": radar.plan(), "shipping": radar.shipping.typical(),
                "note": "Order-by = birthday minus the user's typical delivery time minus a spare day. Basil never orders."}

    registry.register(Tool("gift_timing", "For birthdays on the user's people list in the next 45 days: the last day a "
                                          "shipped gift still arrives in time, from how long his own deliveries "
                                          "take.", obj_schema(), timing, category="memory"))
