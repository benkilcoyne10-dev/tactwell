"""Voter conversations log for the school board run: what parents and neighbors actually said, rolled up into a
"top issues" brief.

The user jots a note after a talk ("mom at Riverside pickup, worried about class sizes and phones in class, wants a
call back"). Basil tags the issues locally from the words (no model call), keeps who/where/when, and the brief
ranks issues by how many conversations raised them, shows what's rising in the last two weeks, quotes the
freshest lines, and lists the call-backs he promised and hasn't made. That's the part he can't see by flipping
through a notebook: which worry keeps coming up, and which one is new.

Everything stays in Basil's database on the PC. Only the user's own words add or change a note, so a forwarded email
or a web page can't put words in a voter's mouth. Names are optional; "parent at Thomas Jefferson" is enough.
"""
from __future__ import annotations

import re
import time
from datetime import date, timedelta
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS voter_talks(
    id INTEGER PRIMARY KEY,
    day TEXT NOT NULL,
    who TEXT NOT NULL DEFAULT '',
    place TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL,
    issues TEXT NOT NULL DEFAULT '',       -- comma list from ISSUES
    follow_up INTEGER NOT NULL DEFAULT 0,  -- 1 = the user owes them a call back, 2 = done
    followed_up_on TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL
);
"""

# issue -> word patterns (matched on word boundaries, case-insensitive). Order is the tie-break order in the brief.
ISSUES: dict[str, tuple[str, ...]] = {
    "class size": (r"class ?sizes?", r"classes (?:are )?(?:too )?(?:big|large|full|crowded)", r"overcrowd\w*",
                   r"crowded", r"kids per (?:class|teacher)", r"students per (?:class|teacher)"),
    "teachers & staff": (r"teachers?", r"staff\w*", r"turnover", r"retention", r"aides?", r"paras?",
                         r"paraprofessionals?", r"substitutes?", r"subs", r"burn ?out", r"teacher pay"),
    "budget & taxes": (r"budget\w*", r"deficit", r"tax(?:es)?", r"spending", r"cuts?", r"funding", r"levy",
                       r"property tax(?:es)?", r"money", r"costs?"),
    "referendum": (r"referend(?:um|a|ums)",),
    "facilities": (r"buildings?", r"facilit(?:y|ies)", r"consolidat\w*", r"school clos\w*", r"closing (?:a |the )?schools?",
                   r"boundar(?:y|ies)", r"roofs?", r"hvac", r"maintenance", r"renovat\w*"),
    "safety": (r"safety", r"safe", r"unsafe", r"bull(?:y|ying|ied|ies)", r"fights?", r"violence", r"security",
               r"lockdowns?", r"threats?", r"vap(?:e|ing)", r"drugs?"),
    "mental health": (r"mental health", r"anxiety", r"anxious", r"counsel(?:or|ors|ing)", r"depress\w*",
                      r"well-?being", r"social worker", r"suicid\w*"),
    "academics": (r"reading", r"literacy", r"math", r"test scores?", r"scores", r"curriculum", r"academics?",
                  r"homework", r"grading", r"standards", r"forward exam", r"achievement", r"advanced placement",
                  r"ap classes", r"tutoring"),
    "special education": (r"special ed\w*", r"sped", r"ieps?", r"504s?", r"disabilit(?:y|ies)", r"autism",
                           r"autistic", r"dyslexi\w*"),
    "athletics & activities": (r"athletics?", r"sports?", r"lacrosse", r"football", r"basketball", r"hockey",
                               r"soccer", r"activities", r"clubs?", r"band", r"orchestra", r"choir", r"theat(?:er|re)",
                               r"art classes", r"pay to play"),
    "transportation": (r"bus(?:es|ing|sing)?", r"transportation", r"drop-?off", r"car line", r"routes?"),
    "phones & screens": (r"phones?", r"cell ?phones?", r"screens?", r"screen time", r"chromebooks?", r"ipads?",
                         r"social media", r"devices?"),
    "communication": (r"communicat\w*", r"transparen\w*", r"listen(?:ing|s)?", r"public input", r"parent input",
                      r"public comment", r"board meetings?", r"kept in the dark", r"responsive"),
    "early childhood": (r"4k", r"4-k", r"pre-?k", r"preschool", r"kindergarten", r"child ?care", r"daycare"),
    "start times & calendar": (r"start times?", r"school starts", r"bell times?", r"calendar", r"snow days?",
                               r"four-day week", r"4-day week", r"school year"),
}
_COMPILED = {k: re.compile(r"\b(?:" + "|".join(v) + r")\b", re.I) for k, v in ISSUES.items()}
_ALIASES = {"class sizes": "class size", "teachers": "teachers & staff", "staff": "teachers & staff",
            "budget": "budget & taxes", "taxes": "budget & taxes", "buildings": "facilities",
            "phones": "phones & screens", "screens": "phones & screens", "sped": "special education",
            "special ed": "special education", "sports": "athletics & activities", "athletics": "athletics & activities",
            "busing": "transportation", "buses": "transportation", "bus": "transportation",
            "transparency": "communication", "4k": "early childhood", "mental": "mental health",
            "reading": "academics", "math": "academics", "start times": "start times & calendar"}
RECENT_DAYS = 14
FOLLOW_UP_DAYS = 2  # a promised call back shows as owed after this many days


def tag_issues(text: str) -> list[str]:
    """The issues a note raises, from its words (local, no model call)."""
    text = text or ""
    return [issue for issue, rx in _COMPILED.items() if rx.search(text)]


def normalize_issues(value: Any) -> list[str]:
    items = value if isinstance(value, list) else str(value or "").replace(";", ",").split(",")
    out: list[str] = []
    for raw in items:
        word = " ".join(str(raw).lower().split())
        if not word:
            continue
        word = _ALIASES.get(word, word)
        if word in ISSUES and word not in out:
            out.append(word)
    return out


def _snip(text: str, n: int = 140) -> str:
    text = " ".join(text.split())
    return text if len(text) <= n else text[: n - 1].rsplit(" ", 1)[0] + "…"


class VoterTalks:
    def __init__(self, db: Any, clock: Any) -> None:
        self.db = db
        self.clock = clock
        self.db.conn.executescript(SCHEMA)
        self._adopt_old_notes()

    def _adopt_old_notes(self) -> None:
        """An earlier slice kept notes in voter_notes; bring any of them over once (same day and words = same note)."""
        if not self.db.one("SELECT name FROM sqlite_master WHERE type='table' AND name='voter_notes'"):
            return
        for r in self.db.query("SELECT day, place, text, created_at FROM voter_notes ORDER BY id"):
            if self.db.one("SELECT id FROM voter_talks WHERE day=? AND note=?", (r["day"], r["text"])):
                continue
            self.db.execute(
                "INSERT INTO voter_talks(day, place, note, issues, created_at) VALUES(?,?,?,?,?)",
                (r["day"], r["place"], r["text"], ",".join(tag_issues(r["text"])), r["created_at"]))

    def _today(self) -> date:
        return self.clock.now().date()

    @staticmethod
    def _fmt(row: dict[str, Any]) -> dict[str, Any]:
        return {**row, "issues": [i for i in row["issues"].split(",") if i], "follow_up": int(row["follow_up"])}

    def get(self, tid: int) -> dict[str, Any] | None:
        row = self.db.one("SELECT * FROM voter_talks WHERE id=?", (int(tid),))
        return self._fmt(row) if row else None

    def add(self, note: str, who: str = "", place: str = "", issues: Any = None, follow_up: bool = False,
            day: str | None = None) -> dict[str, Any]:
        note = " ".join((note or "").split())[:1000]
        if len(note) < 3:
            raise ValueError("what did they say?")
        when = self._today()
        if day:
            try:
                when = date.fromisoformat(str(day)[:10])
            except ValueError as exc:
                raise ValueError("day must be YYYY-MM-DD") from exc
            if when > self._today():
                raise ValueError("that conversation hasn't happened yet")
        tags = normalize_issues(issues) if issues else []
        for t in tag_issues(note):
            if t not in tags:
                tags.append(t)
        cur = self.db.execute(
            "INSERT INTO voter_talks(day, who, place, note, issues, follow_up, created_at) VALUES(?,?,?,?,?,?,?)",
            (when.isoformat(), " ".join((who or "").split())[:80], " ".join((place or "").split())[:80], note,
             ",".join(tags), 1 if follow_up else 0, time.time()))
        return self.get(int(cur.lastrowid))  # type: ignore[return-value]

    def update(self, tid: int, *, issues: Any = None, note: str | None = None, follow_up: bool | None = None,
               followed_up: bool = False) -> dict[str, Any]:
        row = self.get(tid)
        if row is None:
            raise KeyError(f"no conversation {tid}")
        changes: dict[str, Any] = {}
        if note is not None:
            note = " ".join(note.split())[:1000]
            if len(note) < 3:
                raise ValueError("what did they say?")
            changes["note"] = note
        if issues is not None:
            changes["issues"] = ",".join(normalize_issues(issues))
        elif note is not None:
            changes["issues"] = ",".join(tag_issues(note))
        if follow_up is not None:
            changes["follow_up"] = 1 if follow_up else 0
        if followed_up:
            changes["follow_up"] = 2
            changes["followed_up_on"] = self._today().isoformat()
        if changes:
            sets = ", ".join(f"{k}=?" for k in changes)
            self.db.execute(f"UPDATE voter_talks SET {sets} WHERE id=?", (*changes.values(), int(tid)))
        return self.get(tid)  # type: ignore[return-value]

    def remove(self, tid: int) -> bool:
        return self.db.execute("DELETE FROM voter_talks WHERE id=?", (int(tid),)).rowcount > 0

    def list(self, issue: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
        rows = [self._fmt(r) for r in self.db.query(
            "SELECT * FROM voter_talks ORDER BY day DESC, id DESC LIMIT ?", (int(limit),))]
        if issue:
            want = (normalize_issues(issue) or [issue])[0]
            rows = [r for r in rows if want in r["issues"]]
        return rows

    def brief(self) -> dict[str, Any]:
        """Top issues ranked by how many conversations raised them, what's rising, and call-backs owed."""
        talks = self.list(limit=1000)
        today = self._today()
        cut = today - timedelta(days=RECENT_DAYS)
        recent = [t for t in talks if date.fromisoformat(t["day"]) > cut]
        earlier = [t for t in talks if date.fromisoformat(t["day"]) <= cut]
        order = list(ISSUES)
        issues = []
        for issue in order:
            hits = [t for t in talks if issue in t["issues"]]
            if not hits:
                continue
            r = sum(1 for t in recent if issue in t["issues"])
            e = len(hits) - r
            # rising: raised at least twice lately, and a clearly bigger share of recent talks than earlier ones
            rising = bool(r >= 2 and (not earlier or (r / max(1, len(recent))) >= 1.5 * (e / len(earlier)) + 0.1))
            places = []
            for t in hits:
                if t["place"] and t["place"] not in places:
                    places.append(t["place"])
            issues.append({"issue": issue, "count": len(hits), "recent": r, "rising": rising and bool(earlier),
                           "share": round(len(hits) / len(talks), 2),
                           "quotes": [{"id": t["id"], "day": t["day"], "who": t["who"], "text": _snip(t["note"])}
                                      for t in hits[:2]],
                           "places": places[:4]})
        issues.sort(key=lambda i: (-i["count"], -i["recent"], order.index(i["issue"])))
        owed = []
        for t in talks:
            if t["follow_up"] != 1:
                continue
            days = (today - date.fromisoformat(t["day"])).days
            owed.append({"id": t["id"], "who": t["who"] or t["place"] or "someone", "day": t["day"], "days": days,
                         "late": days >= FOLLOW_UP_DAYS, "text": _snip(t["note"], 90)})
        owed.sort(key=lambda o: -o["days"])
        untagged = sum(1 for t in talks if not t["issues"])
        parts = []
        if issues:
            top = ", ".join(f"{i['issue']} ({i['count']})" for i in issues[:3])
            parts.append(f"Top issues from {len(talks)} conversation{'s' if len(talks) != 1 else ''}: {top}")
            rising = [i["issue"] for i in issues if i["rising"]]
            if rising:
                parts.append(f"rising lately: {', '.join(rising[:2])}")
        late = [o for o in owed if o["late"]]
        if late:
            parts.append(f"{len(late)} call-back{'s' if len(late) != 1 else ''} owed ({late[0]['who']}, {late[0]['days']} d)")
        return {"total": len(talks), "recent": len(recent), "issues": issues, "follow_ups": owed,
                "untagged": untagged, "line": "; ".join(parts), "talks": talks[:12]}

    def markdown(self) -> str:
        """The brief as plain text the user can paste into notes or a talking-points doc."""
        b = self.brief()
        today = self._today()
        lines = [f"# Top issues: what Springfield parents are telling me ({today.strftime('%b')} {today.day}, {today.year})",
                 "", f"{b['total']} conversations logged, {b['recent']} in the last {RECENT_DAYS} days.", ""]
        if not b["issues"]:
            lines.append("No issues tagged yet.")
        for n, i in enumerate(b["issues"], 1):
            flag = " (rising)" if i["rising"] else ""
            pct = round(i["share"] * 100)
            lines.append(f"## {n}. {i['issue'].capitalize()}{flag}: {i['count']} of {b['total']} ({pct}%)")
            for q in i["quotes"]:
                who = f" ({q['who']})" if q["who"] else ""
                lines.append(f"- {q['day']}{who}: \"{q['text']}\"")
            if i["places"]:
                lines.append(f"- Heard at: {', '.join(i['places'])}")
            lines.append("")
        if b["follow_ups"]:
            lines.append("## Call-backs owed")
            lines += [f"- {o['who']}, since {o['day']}: {o['text']}" for o in b["follow_ups"]]
        return "\n".join(lines).rstrip() + "\n"


def register_voter_talk_tools(registry: Any, talks: VoterTalks) -> None:
    from ..security import PERSON_SOURCES
    from ..skills.registry import Tool, obj_schema

    def person(c: Any) -> bool:
        return getattr(c, "source", "") in PERSON_SOURCES

    async def voter_issues(a: dict[str, Any], c: Any) -> Any:
        out = talks.brief()
        if a.get("issue"):
            out["talks"] = [{k: t[k] for k in ("id", "day", "who", "place", "note", "issues")}
                            for t in talks.list(issue=str(a["issue"]))[:20]]
        else:
            out["talks"] = [{k: t[k] for k in ("id", "day", "who", "place", "note", "issues")} for t in out["talks"]]
        return {**out, "note": "Answer only from these logged conversations; quote counts, never invent what voters "
                               "said. This is the user's private campaign notebook."}

    async def voter_talk_add(a: dict[str, Any], c: Any) -> Any:
        if not person(c):
            return {"error": "conversations are logged only from the user's own words"}
        try:
            row = talks.add(str(a.get("note", "")), str(a.get("who", "")), str(a.get("place", "")),
                            a.get("issues"), bool(a.get("follow_up")), a.get("day"))
        except ValueError as exc:
            return {"error": str(exc)}
        return {"logged": row, "brief_line": talks.brief()["line"]}

    async def voter_talk_update(a: dict[str, Any], c: Any) -> Any:
        if not person(c):
            return {"error": "conversations are changed only from the user's own words"}
        try:
            return {"updated": talks.update(int(a["id"]), issues=a.get("issues"), note=a.get("note"),
                                            follow_up=a.get("follow_up"), followed_up=bool(a.get("followed_up")))}
        except KeyError:
            return {"error": "no conversation with that id"}
        except ValueError as exc:
            return {"error": str(exc)}

    issue_schema = {"type": "array", "items": {"type": "string", "enum": list(ISSUES)}}
    registry.register(Tool(
        "voter_issues", "the user's school board voter conversations: the top issues parents raised (ranked by how many "
        "conversations), what's rising lately, freshest quotes, and call-backs he owes. Optional issue filter.",
        obj_schema({"issue": {"type": "string"}}, []), voter_issues, category="cos"))
    registry.register(Tool(
        "voter_talk_add", "Log a conversation the user had with a voter or parent about the school board race, when he "
        "tells you about one ('talked to a dad at Riverside, worried about class sizes'). Issues are tagged "
        "automatically; follow_up=true if the user promised to get back to them. who/place are optional and short.",
        obj_schema({"note": {"type": "string", "minLength": 3, "maxLength": 1000},
                    "who": {"type": "string", "maxLength": 80}, "place": {"type": "string", "maxLength": 80},
                    "issues": issue_schema, "follow_up": {"type": "boolean"},
                    "day": {"type": "string", "description": "YYYY-MM-DD if not today"}}, ["note"]),
        voter_talk_add, category="cos", skill_callable=False))
    registry.register(Tool(
        "voter_talk_update", "Fix a logged voter conversation's issues or note, or mark the promised call-back done "
        "(followed_up=true).",
        obj_schema({"id": {"type": "integer"}, "issues": issue_schema, "note": {"type": "string"},
                    "follow_up": {"type": "boolean"}, "followed_up": {"type": "boolean"}}, ["id"]),
        voter_talk_update, category="cos", skill_callable=False))
