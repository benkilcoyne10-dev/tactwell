"""A first win for each pack: one small try-it card that works with no setup and no connection.

Each sample runs the code the real feature runs, on made-up data in memory: a house rule checked against a
simulated house, a made-up bill read by the bill reader, a lift logged into a throwaway lift log. Nothing here
reads or writes the owner's database, moves a device, publishes on the app's event bus or reaches the network.
Every card says it is sample data.
"""
from __future__ import annotations

from datetime import timedelta
from typing import Any

from .clock import Clock

HOUSE_RULE = "If the garage door is open past 10 PM, tell me."
LIFT = "bench 185 for 3 sets of 5"
REST_S = 180  # the same rest the real log starts for a heavy set (integrations/voicelog.py REST_HEAVY_S)


async def home_voice(clock: Any) -> dict[str, Any]:
    from .autonomy.rules import spoken_time
    from .automations import dryrun
    from .automations.parse import parse
    from .automations.rule import action_text, readable

    rule = parse(HOUSE_RULE)  # the real rules engine reads the sentence; nothing is saved
    now = clock.now().replace(hour=22, minute=30, second=0, microsecond=0)
    opened = now - timedelta(minutes=50)
    events = [  # a made-up day in memory: the garage closed, then left open at 9:40 PM
        {"at": (now - timedelta(days=1)).timestamp(), "event": "snapshot", "house": {"garage": {"open": False}}},
        {"at": opened.timestamp(), "event": "device", "kind": "garage", "id": "garage", "state": "open"}]
    replay = dryrun.run(rule, events, now, days=1)  # the same trigger and condition code the engine runs
    rows = [{"label": "Reads as", "value": readable(rule)},
            {"label": "Sample house", "value": f"Garage left open at {spoken_time(opened)}"}]
    if replay["ran"]:
        rows += [{"label": "It would", "value": action_text(a)} for a in rule["actions"]]
    else:
        rows.append({"label": "It would", "value": "stay quiet: the rule isn't met"})
    return {"pack": "home_voice", "title": "Try a house rule", "said_label": "The rule", "said": HOUSE_RULE,
            "rows": rows, "note": "Sample house. No device was touched and nothing was saved."}


async def life_admin(clock: Any) -> dict[str, Any]:
    from .cos.bills import parse_bill
    from .cos.utilities import _when

    now = clock.now()
    due = now.date() + timedelta(days=14)
    mail = {"from": "Sample Water Utility <billing@example.com>", "subject": "Your water bill is ready",
            "date": now.isoformat()}
    body = (f"Account ending 0000, 12 Sample Street.\nAmount due: $84.12\nDue date: {due:%b} {due.day}\n"
            "Water used this period: 3,100 gallons.")
    bill = parse_bill(mail, body) or {}
    day = _when(body, now.date())
    amount = f"${bill['amount']:.2f}" if bill.get("amount") else ""
    by = f"{due:%a, %b} {due.day}" if day == due.isoformat() else ""
    sender = str(bill.get("provider") or "")
    return {"pack": "life_admin", "title": "Read a bill", "said_label": "The sample bill",
            "said": f"From: {mail['from']}\n{mail['subject']}\n{body}",
            "rows": [{"label": "From", "value": sender or "not found"},
                     {"label": "Amount", "value": amount or "not found"},
                     {"label": "Due", "value": by or "not found"}],
            "draft": f"Pay {sender} {amount} by {by}" if sender and amount and by else None,
            "note": "Sample bill. The task is a draft: nothing was added to your tasks."}


async def fitness(clock: Any) -> dict[str, Any]:
    from .cos.lifts import LiftLog, set_text, top_set
    from .db import Database
    from .integrations.fitlog import WorkoutLog

    db = Database(":memory:")  # a throwaway log: the owner's lift log is never opened
    try:
        lifts = LiftLog(db, clock)
        last_week = (clock.now().date() - timedelta(days=7)).isoformat()
        for _ in range(3):
            db.execute("INSERT INTO lift_sets(day, exercise, weight, reps, created_at) VALUES(?,?,?,?,?)",
                       (last_week, "bench", 180.0, 5, 0.0))
        out = WorkoutLog(db, clock, lifts).log(LIFT)
        glance = lifts.glance()
        best = top_set(lifts.sets_on("bench", glance["day"]))
    finally:
        db.close()
    rows = [{"label": "Logged", "value": str(out["say"]).removeprefix("Logged: ").rstrip(".")}]
    last = glance.get("last")
    if last:
        rows.append({"label": "Last time (sample)", "value": ", ".join(last["sets"])})
    if best and glance.get("beat"):
        rows.append({"label": "Record", "value": f"New best set: {set_text(best)}" + (f", up from {last['top']}" if last else "")})
    return {"pack": "fitness", "title": "Log a lift", "said_label": "You say", "said": LIFT, "rows": rows,
            "rest_s": REST_S, "note": "Sample log. Nothing was saved to your workouts."}


SAMPLES = {"home_voice": home_voice, "life_admin": life_admin, "fitness": fitness}


async def run(pack_id: str, clock: Any) -> dict[str, Any]:
    """The pack's sample card. KeyError for a pack that isn't one of the three."""
    return {"sample": True, **await SAMPLES[pack_id](clock)}
