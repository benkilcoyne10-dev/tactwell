"""Program builder for the user's coaching business: a hypertrophy template the user adapts per client and prints.

Two days a week is full body, three is upper / lower / full body, four is upper / lower twice. Swaps are the user's
("Back squat" for "Leg press"). The export is one self-contained page in the workspace drafts: open it and
Print, Save as PDF. Plain code, no model call; nothing is sent to the client.
"""
from __future__ import annotations

import html
import re
from typing import Any

from ._extra import extra

BRAND = extra("programs.brand", "Coaching program")  # the business name printed under the client's name

# (exercise, sets, lowest reps, highest reps)
UPPER_A = [("Bench press", 4, 6, 10), ("Chest-supported row", 4, 8, 12), ("Overhead press", 3, 8, 12),
           ("Lat pulldown", 3, 8, 12), ("Lateral raise", 3, 12, 20), ("Triceps pushdown", 2, 10, 15),
           ("Dumbbell curl", 2, 10, 15)]
LOWER_A = [("Back squat", 4, 6, 10), ("Romanian deadlift", 3, 8, 12), ("Walking lunge", 3, 10, 12),
           ("Leg curl", 3, 10, 15), ("Calf raise", 3, 10, 15), ("Plank (seconds)", 3, 30, 60)]
UPPER_B = [("Incline dumbbell press", 4, 8, 12), ("Pull-up or assisted pull-up", 4, 6, 10), ("Cable row", 3, 10, 12),
           ("Seated dumbbell press", 3, 8, 12), ("Rear delt fly", 3, 12, 20), ("Overhead triceps extension", 2, 10, 15),
           ("Hammer curl", 2, 10, 15)]
LOWER_B = [("Trap bar deadlift", 4, 5, 8), ("Bulgarian split squat", 3, 8, 12), ("Leg press", 3, 10, 15),
           ("Hip thrust", 3, 8, 12), ("Calf raise", 3, 12, 15), ("Hanging knee raise", 3, 8, 15)]
FULL_A = [LOWER_A[0], UPPER_A[0], UPPER_A[1], LOWER_A[1], UPPER_A[4], LOWER_A[5]]
FULL_B = [LOWER_B[0], UPPER_B[0], UPPER_B[1], LOWER_B[1], UPPER_A[2], LOWER_B[5]]
TEMPLATES = {2: [("Full body A", FULL_A), ("Full body B", FULL_B)],
             3: [("Upper", UPPER_A), ("Lower", LOWER_A), ("Full body", FULL_B)],
             4: [("Upper A", UPPER_A), ("Lower A", LOWER_A), ("Upper B", UPPER_B), ("Lower B", LOWER_B)]}
OVERLOAD = ("Pick a weight you can lift for the low end of the range with 2 reps left in you. Add reps each week. "
            "When every set reaches the top of the range, add 5 lb (upper body) or 10 lb (lower body) and start "
            "again at the low end.")
WEEKS = 4


class Programs:
    def __init__(self, workspace: Any) -> None:
        self.workspace = workspace

    @staticmethod
    def build(client: str, days: int = 4, swaps: dict[str, str] | None = None) -> dict[str, Any]:
        client = " ".join(str(client or "").split())[:40]
        if not client:
            raise ValueError("who is it for?")
        if days not in TEMPLATES:
            raise ValueError("a program is 2, 3 or 4 days a week")
        wanted = {str(k).strip().lower(): " ".join(str(v).split())[:60] for k, v in (swaps or {}).items()}
        known = {ex[0].lower() for _, rows in TEMPLATES[days] for ex in rows}
        if missing := sorted(set(wanted) - known):  # a swap that silently did nothing could hurt a client
            raise ValueError(f"not in the {days}-day program: {', '.join(missing)}")
        plan = [{"day": name, "exercises": [{"name": wanted.get(n.lower()) or n, "sets": s, "reps": f"{lo}-{hi}"}
                                            for n, s, lo, hi in rows]} for name, rows in TEMPLATES[days]]
        return {"client": client, "days": days, "plan": plan, "progression": OVERLOAD}

    @staticmethod
    def page(program: dict[str, Any]) -> str:
        e = html.escape
        weeks = "".join(f"<th>Week {i}</th>" for i in range(1, WEEKS + 1))
        blank = "<td></td>" * WEEKS
        tables = []
        for d in program["plan"]:
            rows = "".join(f"<tr><td>{e(x['name'])}</td><td>{x['sets']} x {x['reps']}</td>{blank}</tr>"
                           for x in d["exercises"])
            tables.append(f"<h2>{e(d['day'])}</h2><table><tr><th>Exercise</th><th>Sets x reps</th>{weeks}</tr>"
                          f"{rows}</table>")
        return (f"<!doctype html><meta charset=\"utf-8\"><title>{e(program['client'])}: training program</title>"
                "<style>body{font:14px/1.4 system-ui,sans-serif;margin:32px;color:#111}table{border-collapse:"
                "collapse;width:100%;break-inside:avoid}td,th{border:1px solid #bbb;padding:6px 8px;text-align:left}"
                "td:first-child{width:34%}h1{margin-bottom:0}h2{margin:20px 0 6px;break-after:avoid}</style>"
                f"<h1>{e(program['client'])}</h1><p>{e(BRAND)} · {program['days']} days a week · "
                f"{WEEKS} weeks</p><p>{e(program['progression'])}</p>{''.join(tables)}")

    def export(self, client: str, days: int = 4, swaps: dict[str, str] | None = None) -> dict[str, Any]:
        program = self.build(client, days, swaps)
        slug = re.sub(r"[^a-z0-9]+", "-", program["client"].lower()).strip("-") or "client"
        base, n = f"drafts/program-{slug}", 2
        path = f"{base}.html"
        while self.workspace.path(path).exists():  # an earlier one may have the user's notes: never overwrite it
            path, n = f"{base}-{n}.html", n + 1
        self.workspace.write(path, self.page(program))
        return {**program, "path": path}

    async def instant(self, text: str, person: bool) -> tuple[str, str] | None:
        m = re.match(r"^(?:hey |ok |okay )?(?:basil[, ]+)?(?:build|make|write) (?:a |an )?(?:(?P<days>[234]|two|three|four)"
                     r"[- ]day )?(?:training |lifting )?program for (?:my client )?(?P<who>[a-z][a-z' -]{1,30}?)[.!]?$",
                     text.strip(), re.I)
        if not person or not m or m.group("who").lower() in ("me", "myself", "the week", "today", "tomorrow"):
            return None
        word = (m.group("days") or "4").lower()
        days = {"two": 2, "three": 3, "four": 4}.get(word) or int(word)
        who = m.group("who")
        out = self.export(who[:1].upper() + who[1:], days)
        return (f"Built a {days}-day program for {out['client']}. It's in {out['path']}: open it and print to PDF. "
                "Nothing's sent."), "program_builder"


def register_program_tools(registry: Any, programs: Programs) -> None:
    from ..skills.registry import Tool, obj_schema

    async def handle(a: dict[str, Any], c: Any) -> Any:
        try:
            out = programs.export(str(a.get("client") or ""), int(a.get("days") or 4), a.get("swaps") or None)
        except ValueError as exc:
            return {"error": str(exc)}
        return {**out, "note": "A printable draft in their workspace. Never send it; the user does that."}

    registry.register(Tool(
        "program_builder",
        "Build a coaching client's hypertrophy program (2, 3 or 4 days a week, upper/lower with progressive "
        "overload) as a printable page in the user's workspace. swaps maps a template exercise to its replacement, e.g. "
        "{\"Back squat\": \"Goblet squat\"}.",
        obj_schema({"client": {"type": "string"}, "days": {"type": "integer", "enum": [2, 3, 4]},
                    "swaps": {"type": "object"}}, ["client"]),
        handle, category="cos"))
