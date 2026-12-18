"""Coaching revenue math: Acme Coaching's numbers, worked out from the user's own inputs.

Clients times price minus costs, the months to a target income at the pace he says new clients come in, and the
client count each price needs to reach that target, plus the coaching hours a week each one takes. Plain
arithmetic, no model call, and never advice: Basil doesn't set, suggest or rank a price (the offer page's rule),
he only multiplies what the user gives him.

Where a number isn't given it comes from the user's own stores, and the result says which: paying clients from the
client board (CRM), prices from the offer page's packages once the user has typed them, and anything he saved before
("my costs are $120 a month"). A number nobody gave stays missing and the answer says what's needed.
"""
from __future__ import annotations

import json
import math
import re
from typing import Any

from ..localpack import L

KEY = "coaching.math"
WEEKS_PER_MONTH = 52 / 12
MAX_MONTHS = 60
FIELDS = ("price", "sessions_per_week", "clients", "monthly_costs", "target_monthly", "new_per_month",
          "lost_per_month", "session_minutes")
NOTE = "Arithmetic on your numbers, before taxes. Prices and the choice are yours."


def money(text: Any) -> float | None:
    """"$60", "60/session", "1,200" → a number; "" or words → None."""
    m = re.search(r"\d[\d,]*(?:\.\d+)?", str(text or ""))
    return float(m.group(0).replace(",", "")) if m else None


def per_session(raw: Any, per_week: float, weeks: Any = None) -> float | None:
    """A package price in dollars a session: "$240/month", "$100 a week" and "$960 for 8 weeks" are not per session."""
    amount, t = money(raw), str(raw or "").lower()
    if amount is None or re.search(r"session", t):
        return amount
    if re.search(r"(?:/|\bper |\ba )\s?(?:month|mo\b)|monthly", t):
        return round(amount / (per_week * WEEKS_PER_MONTH), 2)
    if re.search(r"(?:/|\bper |\ba )\s?(?:week|wk)\b|weekly", t):
        return round(amount / per_week, 2)
    span = re.search(r"(?:for|/)\s*(\d{1,2})\s*(?:weeks|wks)", t)
    if span or re.search(r"\b(?:package|total|block|program)\b", t):
        count = int(span[1]) if span else int(weeks or 0)
        return round(amount / (count * per_week), 2) if count else None
    return amount


def _num(v: Any, name: str) -> float | None:
    if v in (None, ""):
        return None
    n = money(v) if isinstance(v, str) else float(v)
    if n is None or n < 0 or (name == "sessions_per_week" and n > 14) or (name == "clients" and n > 500):
        raise ValueError(f"{name} doesn't look right: {v}")
    return n


def months_to(target: float, start_clients: float, new: float, lost: float, per_client: float,
              costs: float) -> int | None:
    """Whole months until profit reaches the target (0: already there), or None if it never does at this pace."""
    clients = start_clients
    for month in range(MAX_MONTHS + 1):
        if clients * per_client - costs >= target - 1e-9:
            return month
        clients = max(0.0, clients + new - lost)
    return None


def figure(n: dict[str, Any]) -> dict[str, Any]:
    """The numbers from a dict of FIELDS (any missing ones skip the rows that need them)."""
    price, spw = n.get("price"), n.get("sessions_per_week") or 1.0
    clients, costs = n.get("clients"), n.get("monthly_costs") or 0.0
    target = n.get("target_monthly")
    out: dict[str, Any] = {"inputs": {k: n[k] for k in FIELDS if n.get(k) is not None}, "lines": [], "missing": []}
    if price is None:
        out["missing"].append("a price per session")
        return out
    per_client = price * spw * WEEKS_PER_MONTH
    out["per_client_month"] = round(per_client)
    if clients is not None:
        revenue = clients * per_client
        out.update(revenue_month=round(revenue), profit_month=round(revenue - costs))
        out["lines"].append(f"{clients:g} client{'s' if clients != 1 else ''} × ${price:g} × {spw:g}/week = "
                            f"${revenue:,.0f} a month; minus ${costs:,.0f} costs = ${revenue - costs:,.0f}.")
        if n.get("session_minutes"):
            hours = clients * spw * n["session_minutes"] / 60
            out["coaching_hours_week"] = round(hours, 1)
            out["lines"].append(f"That's {hours:g} coaching hours a week.")
    else:
        out["missing"].append("how many paying clients")
    if target is not None:
        need = math.ceil((target + costs) / per_client - 1e-9) if per_client else None
        out["clients_needed"] = need
        out["lines"].append(f"${target:,.0f} a month after costs takes {need} client{'s' if need != 1 else ''} at "
                            f"${price:g} × {spw:g}/week.")
        if clients is not None:
            new, lost = n.get("new_per_month"), n.get("lost_per_month") or 0.0
            if new is not None:
                m = months_to(target, clients, new, lost, per_client, costs)
                out["months_to_target"] = m
                pace = f"{new:g} new" + (f" and {lost:g} leaving" if lost else "") + " a month"
                out["lines"].append("Already there at today's count." if m == 0 else
                                    f"At {pace}: {m} month{'s' if m != 1 else ''} to get there." if m is not None else
                                    f"At {pace} it doesn't get there within {MAX_MONTHS} months.")
            else:
                out["missing"].append("new clients a month (for the months to the target)")
    return out


def price_table(prices: list[float], n: dict[str, Any],
                per_week: dict[float, float] | None = None) -> list[dict[str, Any]]:
    """For each price the user names: the client count it needs for the target, and the month at today's count."""
    rows = []
    for p in sorted(set(prices)):
        own = {"sessions_per_week": per_week[p]} if per_week and p in per_week else {}
        f = figure({**n, "price": p, **own})
        rows.append({"price": p, "clients_needed": f.get("clients_needed"), "revenue_month": f.get("revenue_month"),
                     "profit_month": f.get("profit_month"), "months_to_target": f.get("months_to_target")})
    return rows


class CoachingMath:
    def __init__(self, db: Any, crm: Any = None, offer: Any = None) -> None:
        self.db = db
        self.crm = crm
        self.offer = offer

    def saved(self) -> dict[str, float]:
        try:
            data = json.loads(self.db.get_setting(KEY, "{}") or "{}")
        except json.JSONDecodeError:
            data = {}
        return {k: float(v) for k, v in data.items() if k in FIELDS and isinstance(v, (int, float))}

    def save(self, numbers: dict[str, Any]) -> dict[str, float]:
        rows = self.saved()
        for k in FIELDS:
            v = _num(numbers.get(k), k)
            if v is not None:
                rows[k] = v
        self.db.set_setting(KEY, json.dumps(rows))
        return rows

    def offer_prices(self) -> list[dict[str, Any]]:
        """The offer page's packages that the user has priced: name, price, sessions a week."""
        if self.offer is None:
            return []
        try:
            items = ((self.offer.load() or {}).get("packages") or {}).get("items") or []
        except Exception:  # noqa: BLE001
            return []
        priced = []
        for p in items:
            per_week = float(p.get("per_week") or 1)
            price = per_session(p.get("price"), per_week, p.get("weeks"))
            if price is not None:
                priced.append({"name": p.get("name", ""), "price": price, "per_week": per_week})
        return priced

    def paying(self) -> int | None:
        if self.crm is None:
            return None
        try:
            return int(self.crm.board()["counts"].get("paying", 0))
        except Exception:  # noqa: BLE001
            return None

    def numbers(self, given: dict[str, Any]) -> tuple[dict[str, Any], dict[str, str]]:
        """Given numbers over saved ones over the user's stores, and where each came from."""
        n: dict[str, Any] = {}
        src: dict[str, str] = {}
        checked = {k: _num(given.get(k), k) for k in FIELDS}  # a nonsense number is refused before anything else
        saved = self.saved()
        for k in FIELDS:
            v = checked[k]
            if v is not None:
                n[k], src[k] = v, "you, just now"
            elif k in saved:
                n[k], src[k] = saved[k], "your saved numbers"
        if "clients" not in n:
            paying = self.paying()
            if paying is not None:
                n["clients"], src["clients"] = float(paying), "paying clients on your client board"
        if "price" not in n:
            priced = self.offer_prices()
            if priced:
                n["price"], src["price"] = priced[0]["price"], f"the {priced[0]['name']} package on your offer page"
                n.setdefault("sessions_per_week", priced[0]["per_week"])
                src.setdefault("sessions_per_week", f"the {priced[0]['name']} package on your offer page")
        return n, src

    def run(self, given: dict[str, Any] | None = None, prices: list[Any] | None = None) -> dict[str, Any]:
        n, src = self.numbers(given or {})
        out = figure(n)
        out["sources"] = src
        named = [p for p in (_num(x, "price") for x in (prices or [])) if p is not None]
        offered = [] if named else self.offer_prices()
        named += [p["price"] for p in offered]
        if len(set(named)) > 1:  # the offer page's packages each count at their own sessions a week
            out["prices"] = price_table(named, n, {p["price"]: p["per_week"] for p in offered})
        out["note"] = NOTE
        return out


def register_revenue_tools(registry: Any, engine: CoachingMath) -> None:
    from ..skills.registry import Tool, obj_schema

    props = {k: {"type": "number"} for k in FIELDS}
    props["price"]["description"] = "dollars per session (the user's number; never suggest one)"
    props["target_monthly"]["description"] = "monthly income target after costs"

    async def coaching_math(a: dict[str, Any], c: Any) -> Any:
        given = {k: a.get(k) for k in FIELDS}
        if str(a.get("action") or "") == "save":
            return {"saved": engine.save(given)}
        return engine.run(given, list(a.get("prices") or []))

    registry.register(Tool(
        "coaching_math", L("Acme Coaching revenue arithmetic") + " on the user's own numbers: clients × price × sessions minus "
                         "costs, the client count a monthly target needs at each price he names, and the months to "
                         "get there at his pace of new clients. Missing numbers come from his saved ones, the client "
                         "board and the offer page. Never suggests a price or gives advice. action: figure (default) "
                         "or save.",
        obj_schema({"action": {"type": "string", "enum": ["figure", "save"]},
                    "prices": {"type": "array", "items": {"type": "number"},
                               "description": "prices to compare side by side"}, **props}),
        coaching_math, category="info", timeout_s=15))
