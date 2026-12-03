"""Coaching revenue math: arithmetic on the user's own numbers, never a suggested price or advice."""
from __future__ import annotations

import re

import pytest

from basil.cos.revenue import CoachingMath, figure, money, months_to, price_table, register_revenue_tools

BASE = {"price": 60.0, "sessions_per_week": 2.0, "clients": 4.0, "monthly_costs": 150.0, "target_monthly": 3000.0}


def test_money_parses_his_prices() -> None:
    assert money("$60") == 60 and money("60/session") == 60 and money("1,200") == 1200 and money("tbd") is None


def test_clients_times_price_minus_costs_and_clients_needed() -> None:
    f = figure(BASE)
    per = 60 * 2 * 52 / 12  # 520 a month per client
    assert f["per_client_month"] == round(per)
    assert f["revenue_month"] == round(4 * per) and f["profit_month"] == round(4 * per - 150)
    assert f["clients_needed"] == 7  # (3000 + 150) / 520 = 6.06 → 7
    assert "4 clients × $60 × 2/week = $2,080 a month; minus $150 costs = $1,930." in f["lines"]
    assert "new clients a month (for the months to the target)" in f["missing"]


def test_months_to_target_at_his_pace() -> None:
    f = figure({**BASE, "new_per_month": 1})
    assert f["months_to_target"] == 3  # 4 → 7 clients
    assert "At 1 new a month: 3 months to get there." in f["lines"]
    churn = figure({**BASE, "new_per_month": 1, "lost_per_month": 1})
    assert churn["months_to_target"] is None and "doesn't get there" in churn["lines"][-1]
    assert months_to(100, 10, 0, 0, 520, 0) == 0


def test_price_table_and_no_advice_words() -> None:
    rows = price_table([50, 75, 60], {**BASE, "new_per_month": 2})
    assert [r["price"] for r in rows] == [50, 60, 75]
    assert [r["clients_needed"] for r in rows] == [8, 7, 5]
    text = " ".join(figure({**BASE, "new_per_month": 1})["lines"])
    assert not re.search(r"\b(should|recommend|better|best|invest|advise|suggest)\b", text, re.I)


def test_nothing_made_up_without_a_price() -> None:
    f = figure({"clients": 3})
    assert f["missing"] == ["a price per session"] and "revenue_month" not in f
    with pytest.raises(ValueError):
        CoachingMath(None).numbers({"sessions_per_week": 40})


class FakeCRM:
    def board(self):  # type: ignore[no-untyped-def]
        return {"counts": {"lead": 3, "trial": 1, "paying": 2}}


class FakeOffer:
    def __init__(self, prices: list[str]) -> None:
        self.prices = prices

    def load(self):  # type: ignore[no-untyped-def]
        names = ["Foundations", "Build", "All in"]
        return {"packages": {"items": [{"name": names[i], "per_week": i + 1, "price": p}
                                       for i, p in enumerate(self.prices)]}}


def test_missing_numbers_come_from_his_stores_and_say_so(db) -> None:  # type: ignore[no-untyped-def]
    engine = CoachingMath(db, FakeCRM(), FakeOffer(["", "$70", "$65"]))
    out = engine.run({"target_monthly": 2000})
    assert out["inputs"]["clients"] == 2 and out["sources"]["clients"] == "paying clients on your client board"
    assert out["inputs"]["price"] == 70 and out["inputs"]["sessions_per_week"] == 2  # first priced package: Build
    assert "Build package" in out["sources"]["price"]
    assert [r["price"] for r in out["prices"]] == [65, 70]  # both priced packages side by side
    unpriced = CoachingMath(db, FakeCRM(), FakeOffer(["", "", ""])).run({})
    assert unpriced["missing"] == ["a price per session"]  # Basil never fills in a price


def test_saved_numbers_are_reused(db) -> None:  # type: ignore[no-untyped-def]
    engine = CoachingMath(db)
    engine.save({"price": "$55", "monthly_costs": 120, "clients": None})
    assert engine.saved() == {"price": 55.0, "monthly_costs": 120.0}
    out = engine.run({"clients": 5})
    assert out["sources"] == {"price": "your saved numbers", "monthly_costs": "your saved numbers",
                              "clients": "you, just now"}
    assert out["profit_month"] == round(5 * 55 * 52 / 12 - 120)


async def test_coaching_math_tool(db) -> None:  # type: ignore[no-untyped-def]
    from basil.skills.registry import ToolRegistry

    registry = ToolRegistry()
    register_revenue_tools(registry, CoachingMath(db))
    tool = registry.get("coaching_math")
    await tool.handler({"action": "save", "monthly_costs": 100}, None)
    out = await tool.handler({"price": 60, "clients": 3, "target_monthly": 2500, "prices": [50, 60, 80]}, None)
    assert out["profit_month"] == round(3 * 60 * 52 / 12 - 100)
    assert len(out["prices"]) == 3 and "Prices and the choice are yours" in out["note"]


def test_a_monthly_price_is_not_a_session_price() -> None:
    from basil.cos.revenue import per_session

    month = per_session("$240/month", 1)
    assert month is not None and round(month * 52 / 12) == 240
    assert per_session("$960 for 8 weeks", 2) == 60 and per_session("$60/session, 2 a week", 2) == 60
    assert per_session("$65", 2) == 65 and per_session("$900 package", 2) is None
