"""Client progress reports: one page a month per coaching client, from their gym sessions, for the user to send.

The numbers come from the completed sessions in the gym log (integrations/gym.py): how many, how long, and the lifts
The user wrote in a session's notes in his usual shorthand ("squat 3x5 at 185", one per line or split by ";"). Each lift
shows this month's top set beside last month's. The page carries only that client's numbers and the user's own two
sentences: never CRM notes, goals, or a note line that isn't a lift. A session name that fits two clients counts for
neither. Basil sends nothing; the user previews the page and saves the PDF himself.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from html import escape
from typing import Any

from ..localpack import L
from .lifts import MAX_REPS, MAX_WEIGHT, name_variants, parse_sets, set_text, top_set

SCHEMA = """
CREATE TABLE IF NOT EXISTS client_report_words(
    client_id INTEGER NOT NULL,
    name TEXT NOT NULL,      -- ids can be reused after a removal: words follow the person, not the number
    month TEXT NOT NULL,     -- YYYY-MM
    words TEXT NOT NULL,
    PRIMARY KEY(client_id, name, month)
);
"""
GAP_DAYS = 7        # a stretch this long without a session is stated on the page
MAX_WORDS = 400
MAX_SETS = 20


def _tokens(name: str) -> list[str]:
    return re.findall(r"[^\W_]+", (name or "").lower())


def match_client(session_name: str, clients: list[dict[str, Any]]) -> int | None:
    """The one client a session's name means: the same name, or ("Alex M.", "Alex") the only client whose first name
    matches whole and whose later names start the same way. Two candidates mean no one."""
    s = _tokens(session_name)
    if not s:
        return None
    exact = [c["id"] for c in clients if _tokens(c["name"]) == s]
    if exact:
        return exact[0] if len(exact) == 1 else None
    loose = []
    for c in clients:
        t = _tokens(c["name"])
        if len(s) <= len(t) and t[0] == s[0] and all(full.startswith(part) for part, full in zip(s, t)):
            loose.append(c["id"])
    return loose[0] if len(loose) == 1 else None


# a lift is an exercise: "owes me 50 for 4" has the shape and isn't one
_EXERCISE = re.compile(r"squat|bench|dead ?lift|press|\brow|curl|lunge|pull|push|chin|\bdip|raise|extension|fl(?:y|ye|ies)\b|"
                       r"carry|swing|clean|jerk|snatch|thrust|bridge|plank|shrug|step.?up|\brdl|\bohp|hinge|crunch|"
                       r"sit.?up|sled|march|hold|jump|burpee|\blat\b|\bleg|\bhip|glute|calf|tricep|bicep|incline|split|"
                       r"goblet|kettlebell|dumbbell|barbell|machine|cable|farmer|walk|rack|good ?morning|muscle.?up",
                       re.I)


def read_lifts(notes: str) -> tuple[list[dict[str, Any]], list[str]]:
    """A session's notes as (lifts, the lines that aren't one)."""
    lifts, other = [], []
    for line in re.split(r"[\n;]+", notes or ""):
        line = line.strip()
        if not line:
            continue
        p = parse_sets(line)
        if p and _EXERCISE.search(p["exercise"]) and 1 <= p["sets"] <= MAX_SETS and 1 <= p["reps"] <= MAX_REPS and 0 <= p["weight"] <= MAX_WEIGHT:
            lifts.append(p)
        else:
            other.append(line)
    return lifts, other


def _day(d: date) -> str:
    return f"{d:%b} {d.day}"


def _span(a: date, b: date) -> str:
    if a == b:
        return _day(a)
    return f"{_day(a)}–{b.day}" if a.month == b.month else f"{_day(a)}–{_day(b)}"


def _month_start(month: str) -> date:
    if not re.fullmatch(r"\d{4}-\d{2}", month or ""):
        raise ValueError("month must be YYYY-MM")
    try:
        return date(int(month[:4]), int(month[5:]), 1)
    except ValueError as exc:
        raise ValueError("month must be YYYY-MM") from exc


def _next(d: date) -> date:
    return (d.replace(day=28) + timedelta(days=4)).replace(day=1)


def _change(now: dict[str, Any], before: dict[str, Any] | None) -> dict[str, Any] | None:
    """What moved between two top sets: pounds first, reps when the weight held."""
    if before is None:
        return None
    for key, unit in (("weight", "lb"), ("reps", "reps")):
        delta = now[key] - before[key]
        if delta:
            unit = "rep" if unit == "reps" and abs(delta) == 1 else unit
            return {"up": delta > 0, "by": abs(delta), "unit": unit, "text": f"{delta:+g} {unit}"}
    return None


PAGE_CSS = """
body{font:14px/1.45 "Segoe UI",system-ui,sans-serif;color:#16181a;background:#fff;margin:0;padding:18px;
-webkit-print-color-adjust:exact;print-color-adjust:exact}
h1{font-size:20px;margin:2px 0}.f{color:#5c636a;font-size:12px}
.tiles{display:flex;flex-wrap:wrap;gap:8px;margin-top:14px}
.t{background:#f0f2f3;border-radius:10px;padding:8px 12px;flex:1 1 130px}.n{font-size:19px;font-weight:600}
table{width:100%;border-collapse:collapse;margin-top:14px}td,th{text-align:left;padding:5px 4px}th{font-weight:400}
td{border-top:1px solid #e4e7e9}.gap{border:1px dashed #5c636a;border-radius:10px;padding:6px 10px;margin-top:10px}
"""


def _hours(minutes: int) -> str:
    h, m = divmod(minutes, 60)
    return f"{h} h {m} min" if h and m else f"{h} h" if h else f"{m} min"


def page_html(r: dict[str, Any]) -> str:
    """The page the client gets, self-contained and light for printing. Everything typed is escaped."""
    was = escape(r["prev_name"])

    def tile(label: str, now: str, before: str = "") -> str:
        small = f'<div class="f">{was}: {before}</div>' if before else ""
        return f'<div class="t"><div class="f">{escape(label)}</div><div class="n">{escape(now)}</div>{small}</div>'

    s, m, v = r["sessions"], r["minutes"], r["volume"]
    if not s["now"]:
        body = "<p>No sessions logged this month.</p>"
    else:
        tiles = [tile("Sessions", str(s["now"]), str(s["before"] or "")),
                 tile("Time trained", _hours(m["now"]), _hours(m["before"]) if m["before"] else "")]
        if v["now"]:
            tiles.append(tile("Total lifted", f"{v['now']:,} lb", f"{v['before']:,} lb" if v["before"] else ""))
        if r["best_gain"]:
            tiles.append(tile(f"Best gain: {r['best_gain']['name']}", r["best_gain"]["text"]))
        body = f'<div class="tiles">{"".join(tiles)}</div>'
    if r["lifts"]:
        rows = ""
        for x in r["lifts"]:
            moved = f"{'▲' if x['change']['up'] else '▼'} {x['change']['text']}" if x["change"] else ""
            rows += (f'<tr><td>{escape(x["name"])}</td><td><b>{x["now"]}</b></td>'
                     f'<td class="f">{x["before"] or "–"}</td><td>{moved}</td></tr>')
        body += (f'<table><tr class="f"><th>Top set</th><th>{escape(r["title"].split()[0])}</th><th>{was}</th>'
                 f"<th></th></tr>{rows}</table>")
    body += "".join(f'<div class="gap f">{g}</div>' for g in r["gaps"])
    if r["words"]:
        body += f'<p>{escape(r["words"])}</p>'
    name, title = escape(r["client"]["name"]), escape(r["title"])
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{name}, {title}</title>'
            f'<style>{PAGE_CSS}</style></head><body><div class="f">{L("Acme Coaching")}</div><h1>{name}</h1>'
            f'<div class="f">{title} · {escape(r["range"])}</div>{body}</body></html>')


class ClientReports:
    def __init__(self, db: Any, clock: Any, crm: Any) -> None:
        self.db, self.clock, self.crm = db, clock, crm
        self.db.conn.executescript(SCHEMA)

    def _sessions(self, cid: int) -> tuple[list[dict[str, Any]], list[str]]:
        """This client's completed sessions, oldest first, and the logged names that fit more than one client."""
        clients = self.db.query("SELECT id, name FROM clients")
        tz = self.clock.now().tzinfo
        mine, unsure = [], set()
        for row in self.db.query("SELECT * FROM gym_sessions WHERE status='completed' ORDER BY started_at"):
            who = match_client(row["client"], clients)
            if who == cid:
                end = row["ended_at"] or row["started_at"]
                mine.append({"day": datetime.fromtimestamp(row["started_at"], tz).date(),
                             "minutes": max(0, end - row["started_at"]) / 60, "notes": row["notes"]})
            elif who is None:
                first = _tokens(row["client"])[:1]
                if first and sum(_tokens(c["name"])[:1] == first for c in clients) > 1 \
                        and any(c["id"] == cid and _tokens(c["name"])[:1] == first for c in clients):
                    unsure.add(row["client"])
        return mine, sorted(unsure)

    @staticmethod
    def _totals(sessions: list[dict[str, Any]]) -> dict[str, Any]:
        lifts: dict[str, dict[str, Any]] = {}
        volume, unread = 0.0, []
        for s in sessions:
            got, other = read_lifts(s["notes"])
            unread += [{"day": _day(s["day"]), "text": line} for line in other]
            for p in got:
                key = name_variants(p["exercise"])[0]
                entry = lifts.setdefault(key, {"name": p["exercise"], "sets": [], "days": set()})
                entry["sets"].append(p)
                entry["days"].add(s["day"])
                volume += p["sets"] * p["reps"] * p["weight"]
        return {"sessions": len(sessions), "minutes": round(sum(s["minutes"] for s in sessions)),
                "volume": round(volume), "lifts": lifts, "unread": unread}

    def words(self, cid: int, name: str, month: str) -> str:
        row = self.db.one("SELECT words FROM client_report_words WHERE client_id=? AND name=? AND month=?",
                          (cid, name, month))
        return row["words"] if row else ""

    def set_words(self, cid: int, month: str, words: str) -> dict[str, Any]:
        client = self.crm.get(cid)
        if client is None:
            raise KeyError(f"no client {cid}")
        _month_start(month)
        text = " ".join((words or "").split())[:MAX_WORDS]
        self.db.execute("DELETE FROM client_report_words WHERE client_id=? AND name=? AND month=?",
                        (cid, client["name"], month))
        if text:
            self.db.execute("INSERT INTO client_report_words(client_id, name, month, words) VALUES(?,?,?,?)",
                            (cid, client["name"], month, text))
        return self.month(cid, month)

    def month(self, cid: int, month: str = "") -> dict[str, Any]:
        client = self.crm.get(cid)
        if client is None:
            raise KeyError(f"no client {cid}")
        today = self.clock.now().date()
        start = _month_start(month) if month else today.replace(day=1)
        if start > today:
            raise ValueError("that month hasn't started")
        end = _next(start) - timedelta(days=1)
        before = (start - timedelta(days=1)).replace(day=1)
        every, unsure = self._sessions(cid)
        mine = [s for s in every if start <= s["day"] <= end]
        now, prev = self._totals(mine), self._totals([s for s in every if before <= s["day"] < start])

        lifts = []
        for key, entry in sorted(now["lifts"].items(), key=lambda kv: (-len(kv[1]["days"]), kv[1]["name"])):
            best = top_set(entry["sets"])
            old = top_set(prev["lifts"][key]["sets"]) if key in prev["lifts"] else None
            lifts.append({"name": entry["name"].capitalize(), "now": set_text(best),
                          "before": set_text(old) if old else "", "change": _change(best, old)})
        gains = [x for x in lifts if x["change"] and x["change"]["up"] and x["change"]["unit"] == "lb"]
        best_gain = max(gains, key=lambda x: x["change"]["by"], default=None)

        gaps = []
        if mine:
            # from whenever they began (first logged session, or the day they started paying, if earlier)
            began = date.fromisoformat(client["start_date"]) if client.get("start_date") else every[0]["day"]
            begin = max(start, min(began, every[0]["day"]))
            last = min(end, today - timedelta(days=1))  # today may still get a session
            marks = [begin - timedelta(days=1), *sorted({s["day"] for s in mine}), last + timedelta(days=1)]
            for a, b in zip(marks, marks[1:]):
                if (b - a).days - 1 >= GAP_DAYS:
                    gaps.append(f"No sessions {_span(a + timedelta(days=1), b - timedelta(days=1))}")

        running = end >= today
        out = {
            "client": {"id": cid, "name": client["name"]},
            "month": f"{start:%Y-%m}", "title": f"{start:%B %Y}",
            "range": _span(start, min(end, today)) + (" so far" if running else ""),
            "prev_month": f"{before:%Y-%m}", "prev_name": f"{before:%B}",
            "next_month": "" if running else f"{_next(start):%Y-%m}",
            "sessions": {"now": now["sessions"], "before": prev["sessions"]},
            "minutes": {"now": now["minutes"], "before": prev["minutes"]},
            "volume": {"now": now["volume"], "before": prev["volume"]},
            "best_gain": {"name": best_gain["name"], "text": best_gain["change"]["text"]} if best_gain else None,
            "lifts": lifts, "gaps": gaps, "words": self.words(cid, client["name"], f"{start:%Y-%m}"),
            # for the user only, never printed on the page
            "private": {"unread": now["unread"], "unsure_names": unsure},
        }
        return {**out, "line": self.spoken(out), "page": page_html(out)}

    @staticmethod
    def spoken(r: dict[str, Any]) -> str:
        name, month = r["client"]["name"], r["title"].split()[0]
        n, was = r["sessions"]["now"], r["sessions"]["before"]
        if not n:
            line = f"No sessions logged for {name} in {month}."
            return line + (f" {was} in {r['prev_name']}." if was else "")
        line = f"{name} in {month}: {n} session{'s' if n != 1 else ''}"
        line += f", {was} in {r['prev_name']}." if was else "."
        g = r["best_gain"]
        if g:
            line += f" {g['name']} up {g['text'].lstrip('+').replace('lb', 'pounds')}."
        return line


def register_client_report_tools(registry: Any, reports: ClientReports) -> None:
    from ..security import PERSON_SOURCES
    from ..skills.registry import Tool, obj_schema

    async def client_report(a: dict[str, Any], c: Any) -> Any:
        if getattr(c, "source", "") not in PERSON_SOURCES:
            return {"error": "client reports are only read from the user's own conversation"}
        client = reports.crm.find(str(a.get("name", "")))
        if client is None:
            return {"error": "no client by that name (or more than one match)"}
        try:
            out = reports.month(client["id"], str(a.get("month") or ""))
        except ValueError as exc:
            return {"error": str(exc)}
        out.pop("page")  # the HUD shows it; the model needs only the numbers
        return {**out, "spoken": reports.spoken(out),
                "note": "Private to the user. The printable page is in the HUD: Plan, Coaching clients, open the client, "
                "Progress report. Basil sends nothing."}

    registry.register(Tool(
        "client_report", "A coaching client's monthly progress from their gym sessions: sessions, time, lifts from "
        "the session notes against last month, gaps. 'How did Alex do in November?'. month is YYYY-MM, default this "
        "month.", obj_schema({"name": {"type": "string", "minLength": 2}, "month": {"type": "string"}}, ["name"]),
        client_report, category="cos", skill_callable=False))
