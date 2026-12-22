"""Next best move: for each mission, the one highest-leverage action today, picked in code (no model call) from
the mission's real status: a dated step coming up, overdue list items, a missing target, the pace shortfall,
trial clients to convert, the week's training count. Each move carries its reason in one line, with the numbers
that make it worth saying.

Calendar gaps: given ``facts["free"]`` (today's longest free block, from ``cos.weekend.free_blocks``), a training
move names its time. The missions engine passes it from a cached read of today's real events
(``Missions.refresh_calendar``, awaited by the API, the tool and the voice answer; demo calendars are never read).
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Any

SOON_DAYS = 7  # a mission date this close is worth a move
FREE_MIN = 60  # a free block this long (minutes) can hold a session, so a move can name its time


def _clock(moment: datetime) -> str:
    return moment.strftime("%I:%M %p").lstrip("0").replace(":00 ", " ")


def _day(d: date) -> str:
    return f"{d:%a} {d:%b} {d.day}"


def _in(days: int) -> str:
    return "today" if days == 0 else "tomorrow" if days == 1 else f"in {days} days"


def candidates(row: dict[str, Any], today: date, facts: dict[str, Any] | None = None) -> list[tuple[int, dict[str, str]]]:
    """Every move this mission's data supports, with a score (higher first). Pure: the tests drive it directly."""
    facts = facts or {}
    out: list[tuple[int, dict[str, str]]] = []
    name, unit = row.get("name", ""), row.get("unit", "")
    value, target = row.get("value"), row.get("target")

    # a dated step coming up (move-in day, a filing)
    for d in row.get("dates") or []:
        try:
            when = date.fromisoformat(str(d.get("date")))
        except ValueError:
            continue
        days = (when - today).days
        if 0 <= days <= SOON_DAYS and d.get("what"):
            # below anything the numbers say (the user knows his own dates); above an on-pace nudge
            out.append((62 - days * 2, {"move": f"Get ready for {d['what']} ({_day(when)})",
                                        "why": f"{d['what'][:1].upper()}{d['what'][1:]} is {_in(days)}.",
                                        "source": "mission dates"}))

    # the VA mission: a past-due VR&E task, the next one due, an appointment coming up
    if row.get("metric") == "va_steps":
        late = list(facts.get("va_late") or [])
        if late:
            out.append((95, {"move": f"Finish the VR&E task: {late[0]}",
                             "why": f"{len(late)} VR&E task{'s' if len(late) != 1 else ''} past due "
                                    "on your counselor's list.", "source": "the VA hub"}))
        for key, score, verb in (("va_next_task", 78, "Do the VR&E task"), ("va_next_appt", 72, "Get ready for")):
            item = facts.get(key)
            if not item:
                continue
            try:
                when = date.fromisoformat(str(item.get("date")))
            except ValueError:
                continue
            days = (when - today).days
            if 0 <= days <= SOON_DAYS:
                out.append((score - days * 2, {"move": f"{verb}: {item['title']}"[:120],
                                               "why": f"{'Due' if key == 'va_next_task' else 'It is'} {_in(days)} "
                                                      f"({_day(when)}).", "source": "the VA hub"}))
        ev = facts.get("va_evidence")
        if ev:  # a claim waiting on a document is a claim that can't move
            for_claim = f" for {ev['claim']}" if ev.get("claim") else ""
            by = ""
            try:
                if ev.get("date"):
                    when = date.fromisoformat(str(ev["date"]))
                    by = f", needed {_in((when - today).days)}" if when >= today else f", wanted by {_day(when)}"
            except ValueError:
                by = ""
            n = int(ev.get("needed") or 1)
            out.append((76, {"move": f"Get the evidence: {ev['title']}"[:120],
                             "why": f"{n} piece{'s' if n != 1 else ''} of evidence still needed{for_claim}{by}.",
                             "source": "the VA hub"}))
        if row.get("proposed"):
            out.append((20, {"move": f"Confirm or edit the {name} mission",
                             "why": "Basil proposed it from your VA mail; nothing counts as yours until you do.",
                             "source": "missions"}))
        return out

    # overdue items on a list mission
    overdue = int(facts.get("overdue") or 0)
    if overdue:
        out.append((95, {"move": f"Clear the {overdue} past-date item{'s' if overdue != 1 else ''} on the move list",
                         "why": f"{overdue} past {'its' if overdue == 1 else 'their'} date"
                                + (f"; {row['days_left']} days to the deadline." if row.get("days_left") is not None else "."),
                         "source": "the move-and-launch list"}))

    # no target: the mission can't be judged until it has one
    if value is not None and not target:
        note = str(row.get("target_note") or "")
        move = f"Set a target for {name}"
        out.append((70, {"move": move,
                         "why": f"At {value:g} {unit} with no target, Basil can't tell if it's on track"
                                + (f" ({note})." if note else "."),
                         "source": "missions"}))

    # trial clients are the shortest path to paying ones
    trial, lead = int(facts.get("trial") or 0), int(facts.get("lead") or 0)
    if row.get("metric") == "paying_clients" and target and value is not None and value < target and (trial or lead):
        short = target - value
        if trial:
            out.append((80, {"move": f"Ask your {trial} trial client{'s' if trial != 1 else ''} to sign on as paying",
                             "why": f"{value:g} of {target:g} paying; {short:g} more needed"
                                    + (f" by the deadline, {row['days_left']} days out." if row.get("days_left") is not None else "."),
                             "source": "the coaching CRM"}))
        else:
            who = "your lead" if lead == 1 else f"one of your {lead} leads"
            out.append((65, {"move": f"Book a trial session with {who}",
                             "why": f"No one is in trial; {short:g} paying client{'s' if short != 1 else ''} still needed.",
                             "source": "the coaching CRM"}))

    # a mission made of named steps: the next one, by name
    steps = facts.get("steps") or []
    if steps and value is not None and value < len(steps):
        n = int(value)
        out.append((76, {"move": steps[n], "why": f"Step {n + 1} of {len(steps)}.", "source": "the plan"}))

    # the pace says more is needed per day than is happening
    pace = row.get("pace") or {}
    need = pace.get("need_per_day")
    if row.get("kind") != "rate" and target and value is not None and value < target and need:
        behind = row.get("status") in ("behind", "at_risk")
        per = pace.get("per_day")
        # a count that went down has no daily rate worth saying ("-0.464 a day lately", Dec 12)
        rate = f" vs {per:g} a day lately" if per is not None and per > 0.001 else ""
        from .missions import _need_text  # here: missions imports this module

        needs = f"about {need:g} a day" if need >= 0.95 else _need_text(need)  # not "0.05 a day"
        n = max(1, round(need)) if need >= 1 else 1
        one = unit[:-1] if n == 1 and unit.endswith("s") else unit
        day = " today" if need >= 0.5 else ""  # a goal of 24 books a year doesn't ask for one today
        move = (f"Finish {n} {one}{day}" if unit in ("list items", "steps")
                else f"{n} more {one}{day}, on the way to {target:g}")
        out.append((75 if behind else 40,
                    {"move": move,
                     "why": f"{value:g} of {target:g}; the deadline needs {needs}{rate}.",
                     "source": row.get("source") or "missions"}))

    # a weekly habit short this week
    if row.get("kind") == "rate" and target and value is not None and value < target:
        # the count is a rolling 7 days, not a calendar week, so the reason says how far below the target it is
        gap = target - value
        score = 85 if gap >= 2 else 50
        free = facts.get("free")  # today's longest free block (start, end) from the calendar, when known
        move = "Train today"
        if free and (free[1] - free[0]).total_seconds() >= FREE_MIN * 60:
            move = f"Train at {_clock(free[0])}; you're free until {_clock(free[1])}"
        out.append((score, {"move": move,
                            "why": f"{value:g} of {target:g} days in the last 7; {gap:g} short of the target.",
                            "source": row.get("source") or "workouts"}))

    # a proposed mission: it isn't the user's until he says so
    if row.get("proposed"):
        out.append((20, {"move": f"Confirm or edit the {name} mission",
                         "why": "Basil proposed it; nothing counts toward it as yours until you do.",
                         "source": "missions"}))
    return out


def next_move(row: dict[str, Any], today: date, facts: dict[str, Any] | None = None) -> dict[str, str] | None:
    """The single best move for a mission, or None when there's nothing useful to say (done, or no data)."""
    if row.get("status") == "done":
        return None
    picks = candidates(row, today, facts)
    if not picks:
        return None
    picks.sort(key=lambda p: -p[0])
    return picks[0][1]
