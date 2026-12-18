"""The 14-day dry run (D16-7): before a rule can be switched on, replay the last 14 days of recorded events through
the same trigger and condition code the engine uses, and list when it would have run or been skipped, and why.

The house state is rebuilt from the newest daily snapshot before the window and the device events after it. A rule's
own changes (source ``rule:...``) never start a device rule here either. Nothing is changed: no light, no speech.
"""
from __future__ import annotations

import copy
from datetime import datetime, timedelta, tzinfo
from typing import Any, Mapping, Sequence

from . import logic
from .rule import action_text

DAYS = 14
SHOW = 40  # rows the card lists; the counts cover everything


def _in_quiet(moment: datetime, start: str, end: str) -> bool:
    from ..cos.checkins import in_quiet_hours
    return in_quiet_hours(moment, start, end)


def run(rule: Mapping[str, Any], events: Sequence[Mapping[str, Any]], now: datetime, *, lat: float | None = None,
        lon: float | None = None, calendar: Sequence[Mapping[str, Any]] = (), rooms: Mapping[str, str] | None = None,
        quiet: tuple[str, str] = ("22:00", "08:00"), days: int = DAYS) -> dict[str, Any]:
    tz: tzinfo | None = now.tzinfo
    start = now - timedelta(days=days)
    start_ts = start.timestamp()
    house: dict[str, Any] = {}
    presence = "unknown"
    states: dict[tuple[str, str], str] = {}

    def load(snap: Mapping[str, Any]) -> None:
        nonlocal house, presence
        house = copy.deepcopy(dict(snap.get("house") or {}))
        presence = str(snap.get("presence") or presence)
        for key in house.get("rooms") or {}:
            for kind in ("light", "motion"):
                s = logic.device_state(kind, key, house)
                if s:
                    states[(kind, key)] = s

    ordered = sorted(events, key=lambda e: float(e["at"]))
    before = [e for e in ordered if e["at"] < start_ts]
    window = [e for e in ordered if e["at"] >= start_ts]
    for e in before:  # the state when the window opens
        if e.get("event") == "snapshot":
            load(e)
        elif e.get("event") == "device":
            logic.apply_device(house, e["kind"], e["id"], e["state"])
            states[(e["kind"], e["id"])] = e["state"]
        elif e.get("event") == "presence":
            presence = str(e.get("state") or presence)
    recorded_from = float(ordered[0]["at"]) if ordered else now.timestamp()
    covered = max(0.0, min(days, (now.timestamp() - max(recorded_from, start_ts)) / 86400))

    trigger = rule["trigger"]
    minute_kind = trigger["type"] in ("time", "sun", "calendar")
    rows: list[dict[str, Any]] = []
    last_run: datetime | None = None
    pending: list[tuple[datetime, str]] = []  # (check again at, why) for a delayed rule
    world_rooms = dict(rooms or {})

    def world(moment: datetime) -> logic.World:
        return logic.World(moment, house, presence, lat, lon, world_rooms)

    def finish(moment: datetime, why: str) -> None:
        nonlocal last_run
        ok, reason = logic.check_all(rule["conditions"], world(moment))
        if not ok:
            rows.append({"at": moment.isoformat(timespec="minutes"), "ran": False, "why": f"{why}, but after the "
                         f"wait {reason}"})
            return
        last_run = moment
        rows.append({"at": moment.isoformat(timespec="minutes"), "ran": True, "why": why})

    def hit(moment: datetime, why: str) -> None:
        if last_run is not None and moment - last_run < timedelta(minutes=int(rule.get("cooldown_min") or 5)):
            rows.append({"at": moment.isoformat(timespec="minutes"), "ran": False,
                         "why": f"{why}, but it had just run"})
            return
        if rule.get("skip_quiet") and _in_quiet(moment, *quiet):
            rows.append({"at": moment.isoformat(timespec="minutes"), "ran": False, "why": f"{why}, but it was quiet "
                         "hours"})
            return
        ok, reason = logic.check_all(rule["conditions"], world(moment))
        if not ok:
            rows.append({"at": moment.isoformat(timespec="minutes"), "ran": False, "why": f"{why}, but {reason}"})
            return
        if rule.get("delay_min"):
            pending.append((moment + timedelta(minutes=int(rule["delay_min"])), why))
            return
        finish(moment, why)

    def due(until: datetime) -> None:
        while pending and pending[0][0] <= until:
            at, why = pending.pop(0)
            finish(at, why)

    def minutes_until(until: datetime, since: datetime) -> datetime:
        m = since
        while m < until:
            due(m)
            reason = logic.minute_hit(trigger, m, lat, lon, calendar)
            if reason:
                hit(m, reason)
            m += timedelta(minutes=1)
        return m

    cursor = start.replace(second=0, microsecond=0) + timedelta(minutes=1)
    for e in window:
        moment = datetime.fromtimestamp(float(e["at"]), tz)
        if minute_kind:
            cursor = minutes_until(moment, cursor)
        due(moment)
        kind = e.get("event")
        if kind == "snapshot":
            load(e)
        elif kind == "device":
            k, i, s = e["kind"], e["id"], e["state"]
            prev = states.get((k, i))
            states[(k, i)] = s
            logic.apply_device(house, k, i, s)
            if not str(e.get("source") or "").startswith("rule:") and logic.device_hit(trigger, k, i, s, prev):
                hit(moment, f"the {k.replace('_', ' ')} {i.replace('_', ' ')} went {s}")
        elif kind == "presence":
            prev, presence = presence, str(e.get("state") or "")
            if logic.presence_hit(trigger, presence, str(e.get("previous") or prev)):
                hit(moment, "you got home" if presence == "home" else "everyone left")
        elif kind == "mail":
            reason = logic.mail_hit(trigger, e)
            if reason:
                hit(moment, reason)
    if minute_kind:
        minutes_until(now, cursor)
    due(now)

    ran = sum(1 for r in rows if r["ran"])
    skipped = len(rows) - ran
    span = f"the last {days} days" if covered >= days - 0.01 else \
        f"the {max(1, round(covered))} day{'s' if round(covered) != 1 else ''} recorded so far"
    if not rows:
        summary = f"In {span} it would never have run."
    else:
        summary = (f"In {span} it would have run {ran} time{'s' if ran != 1 else ''}"
                   + (f" and been skipped {skipped} time{'s' if skipped != 1 else ''}." if skipped else "."))
    note = "" if covered >= days - 0.01 else f"Fewer than {days} days are recorded, so this is a short look back."
    acts = [action_text(dict(a), rooms) for a in rule["actions"]]
    return {"summary": summary, "ran": ran, "skipped": skipped, "days": round(covered, 1), "note": note,
            "rows": rows[-SHOW:][::-1], "would_do": acts}
