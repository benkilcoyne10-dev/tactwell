"""Smarter, not naggy: what Basil says unasked carries information, never a generic reminder.

The user's rule: "make it smarter, not me dumber." Pinned three ways: the modules that speak up
on their own contain no stock nagging phrases, the lines they build from real data say the data, and the
persona and briefing prompt tell the model the same rule.
"""
from __future__ import annotations

import ast
import re
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from basil.brain.persona import build_system_prompt
from basil.clock import Clock
from basil.cos.headsup import HeadsUp
from basil.tools.briefing import BriefingService

CHI = ZoneInfo("America/Chicago")
SRC = Path(__file__).resolve().parent.parent / "basil"
# Everything that speaks up unasked: heads-up and the evening look-ahead, check-ins, the briefing's plain
# text, presence, mood and moments, plan nudges, house alerts, protocols and the status line.
PROACTIVE = ["cos/headsup.py", "cos/inactivity.py", "cos/first_arrival.py", "cos/anniversaries.py", "cos/taxdocs.py", "cos/giftradar.py", "cos/trials.py", "cos/protein.py",
             "cos/checkins.py", "cos/bond.py", "cos/fresh_start.py", "cos/rewind.py", "cos/review.py",
             "presence.py", "autonomy/rules.py", "autonomy/reactor.py", "autonomy/escalate.py", "protocols.py",
             "tools/briefing.py", "app.py", "lockpin.py", "lockinclusion.py", "cos/bedtime.py", "cos/morningplan.py",
             "habackup.py", "cos/proactive_rules.py"]
NAGGING = re.compile(r"\b(pack and|charge (everything|your)|don'?t forget|remember to|make sure (you|to)|bring your|"
                     r"grab your|drink (some )?water|stay hydrated|extra time on the roads?|leave early|safe travels|"
                     r"drive safe|you'?ve got this)\b", re.IGNORECASE)


def _strings(path: Path) -> list[str]:
    """String literals a module could say (f-string parts included), minus docstrings."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docs = {id(node.body[0].value) for node in ast.walk(tree)
            if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
            and node.body and isinstance(node.body[0], ast.Expr) and isinstance(node.body[0].value, ast.Constant)}
    return [n.value for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs]


@pytest.mark.parametrize("module", PROACTIVE)
def test_nothing_that_speaks_up_contains_stock_nagging(module):
    found = [s for s in _strings(SRC / module) if NAGGING.search(s)]
    assert found == [], f"{module} has generic reminders: {found}"


class Google:
    async def events(self, start, end):
        return [{"id": "f1", "title": "Flight to Chicago O'Hare (AA 4482)", "start": "2026-11-27T17:33:00-06:00",
                 "location": "Denver DEN"}]


class Weather:
    enabled = True

    async def get(self):
        return {"available": True, "now": {}, "hours": [],
                "days": [{"date": "2026-11-27", "high_f": 31.2, "low_f": 20, "label": "Snow showers", "precip_pct": 80}]}


class Health:
    def summary(self, day):
        return {"demo": False, "readiness": {"score": 41, "reasons": ["short sleep (5.1 h)", "HRV below your baseline"]},
                "latest": {"body_battery": 22}}


async def test_the_night_before_a_flight_says_facts_not_chores(db):
    clock = Clock("America/Chicago")
    clock.freeze(datetime(2026, 11, 26, 20, 31, tzinfo=CHI))
    hu = HeadsUp(clock, db, Weather(), Google(), Health())
    evening = await hu.evening()
    assert "airport by 3:33 PM" in evening and "31 and snow showers, 80% chance." in evening
    assert not NAGGING.search(evening) and "pack" not in evening.lower() and "charge" not in evening.lower()
    texts = [i["text"] for i in await hu.items()]
    assert "Go easy today: readiness 41 · short sleep (5.1 h), HRV below your baseline" in texts  # what the watch says
    assert not any(NAGGING.search(t) for t in texts)


async def test_the_model_is_told_the_rule(db, bus):
    assert "Smarter, not naggy" in build_system_prompt("the user") and "Never generic reminders" in build_system_prompt("the user")

    class Brain:
        available = True
        prompts: list[str] = []

        def reset(self, session):
            pass

        async def ask(self, prompt, session, source, room, **kw):
            self.prompts.append(prompt)
            return type("R", (), {"text": "Morning."})()

    brain = Brain()
    clock = Clock("America/Chicago")
    clock.freeze(datetime(2026, 11, 27, 7, 30, tzinfo=CHI))
    await BriefingService(clock, bus, db, brain=brain).run(speak=False)
    assert "no generic reminders or advice" in brain.prompts[0]
