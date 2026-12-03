"""Decision pre-mortem (BACKLOG §23): before a big decision, how it could fail, the early warning signs, and what to
check first, from the user's own numbers.

Plain code over the missions board. The decision is matched to the missions it touches (by their names, outcomes,
people and places; if it names none, every active mission, since a big decision competes with all of them for time).
For each one:
- how it could fail: the miss in numbers ("finish short of 3 paying clients by Jan 31: 1 now, about 0.03 a day
  needed"), or, with no target set, that a slip won't show on the board;
- an early warning sign: a dated tripwire on the mission's own metric, a third of the way to its deadline (at least a
  week out): "under 2 paying clients on Dec 20 means the Jan 31 date is in danger"; for a weekly habit, two weeks in a
  row under its target;
- what to check first: the mission's blocker, else its next move.
Fixed dates the missions hold inside the next 30 days are listed as collisions, and past decisions on the same words
come along so the user sees what he already settled. Each pre-mortem is saved with its tripwires; ``check()`` reads them
against today's board and says which tripped. Nothing here recommends: the choice stays the user's.
"""
from __future__ import annotations

import json
import re
import time
from datetime import date, timedelta
from typing import Any

KEY = "premortem.list"
KEEP = 30
COLLIDE_DAYS = 30
_WORD = re.compile(r"[a-z0-9][a-z0-9'-]*")
_STOP = {"the", "a", "an", "to", "of", "and", "or", "we", "i", "about", "what", "on", "for", "with", "go", "is", "it",
         "that", "this", "in", "my", "our", "should", "take", "taking", "do", "doing", "if", "start", "starting", "be",
         "his", "him", "he", "as", "at", "up", "out", "from", "by", "more", "less", "new", "job", "big"}


def _words(text: str) -> set[str]:
    return {w.rstrip("s") for w in _WORD.findall((text or "").lower()) if w not in _STOP and len(w) > 2}


def _day(d: date) -> str:
    return f"{d:%b} {d.day}"


def _n(v: Any) -> str:
    return f"{float(v):g}"


def touches(decision: str, rows: list[dict[str, Any]], ids: list[str] | None = None) -> list[dict[str, Any]]:
    live = [m for m in rows if m.get("status") != "done" and m.get("state", "active") == "active"]
    if ids:
        return [m for m in live if m["id"] in set(ids)]
    want = _words(decision)
    hit = []
    for m in live:
        have = _words(" ".join([m.get("name", ""), m.get("outcome", ""), m.get("unit", ""), m["id"].replace("-", " "),
                                *(m.get("people") or []), *(m.get("places") or [])]))
        if want & have:
            hit.append(m)
    return hit or live


def _one(m: dict[str, Any], today: date) -> dict[str, Any]:
    name, unit = m["name"], m.get("unit") or ""
    value, target = m.get("value"), m.get("target")
    pace = m.get("pace") or {}
    fail = warn = None
    trip: dict[str, Any] | None = None
    if m.get("kind") == "rate":
        if target:
            now = pace.get("per_week", value)
            fail = (f"{name} slips under {_n(target)} {unit} while the decision takes your time "
                    f"(averaging {_n(now)} now)." if now is not None else
                    f"{name} slips under {_n(target)} {unit} while the decision takes your time.")
            warn = f"Two weeks in a row under {_n(target)} {unit}."
            # counted only from two full weeks after the decision, never on the state he already knew
            trip = {"mission": m["id"], "kind": "rate", "below": float(target), "weeks": 2,
                    "after": (today + timedelta(days=14)).isoformat()}
    elif target and m.get("deadline"):
        deadline = date.fromisoformat(m["deadline"])
        need = pace.get("need_per_day")
        have = float(value or 0)
        fail = (f"{name} finishes short of {_n(target)} {unit} by {_day(deadline)}: {_n(have)} now"
                + (f", about {_n(round(need, 2))} a day needed." if need else "."))
        days = max(1, (deadline - today).days)
        step = max(7, days // 3)
        at = min(today + timedelta(days=step), deadline - timedelta(days=1)) if days > 1 else deadline
        if need is None:
            need = max(0.0, float(target) - have) / days
        expect = min(float(target), have + need * max(0, (at - today).days))
        line_at = int(expect) if expect > have else have
        warn = (f"Under {_n(line_at)} {unit} on {_day(at)} means the {_day(deadline)} date is in danger." if line_at > have
                else f"No movement by {_day(at)} means the {_day(deadline)} date is in danger.")
        trip = {"mission": m["id"], "kind": "total", "by": at.isoformat(), "below": float(line_at), "from": have,
                "deadline": deadline.isoformat()}
    else:
        fail = (f"{name} has no target{' or deadline' if not m.get('deadline') else ''} yet, so a slip from this "
                f"decision won't show on the board" + (f" ({m['target_note']})." if m.get("target_note") else "."))
    check_first = None
    if m.get("blockers"):
        b = m["blockers"][0]
        check_first = b.get("what") or b.get("line") or str(b) if isinstance(b, dict) else str(b)
    elif m.get("next_move"):
        check_first = m["next_move"].get("move")
    return {"mission": m["id"], "name": name, "now": m.get("line", ""), "fail": fail, "warn": warn, "tripwire": trip,
            "check_first": check_first}


def compose(decision: str, rows: list[dict[str, Any]], today: date, past: list[dict[str, Any]] | None = None,
            ids: list[str] | None = None) -> dict[str, Any]:
    decision = " ".join(str(decision or "").split())[:300]
    if len(decision) < 4:
        raise ValueError("say what you're deciding")
    hit = touches(decision, rows, ids)
    items = [_one(m, today) for m in hit]
    soon = today + timedelta(days=COLLIDE_DAYS)
    collisions = []
    for m in hit:
        for d in m.get("dates") or []:
            try:
                when = date.fromisoformat(d["date"])
            except (KeyError, TypeError, ValueError):
                continue
            if today <= when <= soon:
                collisions.append({"date": when.isoformat(), "line": f"{_day(when)}: {d.get('what', '')} ({m['name']})"})
    collisions.sort(key=lambda c: c["date"])
    parts = [f"Pre-mortem: {decision}."]
    fails = [i["fail"] for i in items if i["fail"]]
    if fails:
        parts.append("How it could fail: " + " ".join(fails))
    warns = [f"{i['name']}: {i['warn']}" for i in items if i["warn"]]
    if warns:
        parts.append("Early warning signs: " + " ".join(w if w.endswith(".") else w + "." for w in warns))
    if collisions:
        parts.append("Fixed dates in the next 30 days: " + "; ".join(c["line"] for c in collisions) + ".")
    checks = [f"{i['check_first']} ({i['name']})" for i in items if i["check_first"]]
    if checks:
        parts.append("Check first: " + "; ".join(checks[:3]) + ".")
    if past:
        parts.append("Already decided: " + "; ".join(f"{p['what']} ({p['day']})" for p in past[:3]) + ".")
    return {"decision": decision, "missions": items, "collisions": collisions, "past": past or [],
            "text": "\n\n".join(parts)}


def tripped(pm: dict[str, Any], rows: list[dict[str, Any]], today: date) -> list[str]:
    """The tripwires in one saved pre-mortem that today's board has crossed."""
    by_id = {m["id"]: m for m in rows}
    out = []
    for item in pm.get("missions") or []:
        t = item.get("tripwire")
        m = by_id.get((t or {}).get("mission"))
        if not t or not m or m.get("status") == "done":
            continue
        if t["kind"] == "total":
            value = float(m.get("value") or 0)
            # a "no movement" warning is saved with the line at the starting value: not moving is what trips it
            still = t["below"] <= float(t.get("from", t["below"] - 1))
            if today >= date.fromisoformat(t["by"]) and (value <= float(t["from"]) if still else value < t["below"]):
                why = "no further than at" if still else "under"
                out.append(f"{m['name']} is at {_n(value)} on {_day(today)}, {why} the {_n(t['below'])} "
                           f"tripwire set before \"{pm['decision']}\".")
        elif t["kind"] == "rate" and today >= date.fromisoformat(t.get("after") or "1970-01-01"):
            # each reading covers seven days, so two weeks are today's reading and the one a week back
            weeks = [m.get("value"), m.get("week_ago")]
            if all(x is not None and float(x) < t["below"] for x in weeks):
                out.append(f"{m['name']} has been under {_n(t['below'])} for 2 weeks since "
                           f"\"{pm['decision']}\".")
    return out


class PreMortems:
    def __init__(self, db: Any, clock: Any, missions: Any, decisions: Any = None, manual: Any = None,
                 lessons: Any = None) -> None:
        self.db, self.clock, self.missions, self.decisions = db, clock, missions, decisions
        self.manual = manual  # The user's operating manual: what drains him and his rules ride along, in his words
        self.lessons = lessons  # his lessons from a similar situation come back, quoted

    def saved(self) -> list[dict[str, Any]]:
        try:
            data = json.loads(self.db.get_setting(KEY, "[]") or "[]")
        except ValueError:
            return []
        return [p for p in data if isinstance(p, dict)] if isinstance(data, list) else []

    def run(self, decision: str, ids: list[str] | None = None) -> dict[str, Any]:
        rows = self.missions.board()["missions"]
        past = self.decisions.search(decision, 3) if self.decisions is not None else []
        out = compose(decision, rows, self.clock.now().date(), past, ids)
        if self.manual is not None:
            mine = [f"{e['text']}" for e in self.manual.entries() if e.get("section") in ("drains", "rules")]
            if mine:
                out["manual"] = mine
                out["text"] += "\n\nYour own words: " + "; ".join(mine[:4]) + "."
        if self.lessons is not None:
            try:
                from .lessons import line

                past = self.lessons.relevant(decision, 2)
            except Exception:  # noqa: BLE001 - the lessons store never sinks a pre-mortem
                past = []
            if past:
                out["lessons"] = past
                out["text"] += "\n\nLast time: " + " ".join(line(r) for r in past)
        out["at"] = time.time()
        out["day"] = self.clock.now().date().isoformat()
        self.db.set_setting(KEY, json.dumps((self.saved() + [out])[-KEEP:]))
        return out

    def check(self) -> list[dict[str, Any]]:
        rows = self.missions.board()["missions"]
        today = self.clock.now().date()
        return [{"decision": p["decision"], "day": p.get("day"), "tripped": t}
                for p in self.saved() if (t := tripped(p, rows, today))]


def register_premortem_tools(registry: Any, pms: PreMortems) -> None:
    from ..skills.registry import Tool, obj_schema

    async def pre_mortem(a: dict[str, Any], c: Any) -> Any:
        if a.get("check"):
            hits = pms.check()
            return {"tripped": hits, "note": "" if hits else "No tripwire from a past pre-mortem has tripped."}
        try:
            out = pms.run(a.get("decision", ""), a.get("missions") or None)
        except ValueError as exc:
            return {"error": str(exc)}
        return {**{k: v for k, v in out.items() if k != "at"},
                "note": "Present it as: how it could fail, early warning signs (with the dates), what to check first. "
                        "Every number is from his missions board. Facts, not advice: the decision stays the user's."}

    registry.register(Tool(
        "pre_mortem", "Before a big decision the user is weighing ('taking the Greenheck second shift'), how it could fail "
                      "across the missions it touches, dated early-warning tripwires on their own numbers, fixed dates "
                      "it collides with, what to check first, and what he already decided on it. Saves the tripwires; "
                      "check=true says which past ones have tripped. missions: optional mission ids.",
        obj_schema({"decision": {"type": "string", "maxLength": 300}, "missions": {"type": "array", "items": {"type": "string"}},
                    "check": {"type": "boolean"}}), pre_mortem, category="cos", timeout_s=15))
