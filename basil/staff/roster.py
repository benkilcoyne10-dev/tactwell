"""Who works for Basil: the roster, each employee's job, and the work they've done.

Basil hires, briefs, assigns and lets go on his own (the user's rule: the staff answer to Basil). The
starter team is hired once, on the first start; anyone let go stays gone.
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import asdict, dataclass, field
from typing import Any

from .policy import tier

MAX_ACTIVE = 12
EFFORTS = ("low", "medium", "high")
DAYS = ("daily", "weekdays", "weekends")
NAME_RE = re.compile(r"^[A-Z][A-Za-z]{1,19}$")
RESERVED = {"basil", "staff", "everyone", "team"}
HIRED_KEY = "staff.starters_hired"
ADDED_KEY = "staff.added.{}"  # one per later hire: set once he's been hired (or was already here)

SCHEMA = """
CREATE TABLE IF NOT EXISTS staff (
    key TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    title TEXT NOT NULL,
    emoji TEXT NOT NULL DEFAULT '',
    brief TEXT NOT NULL,
    voice TEXT NOT NULL DEFAULT '',
    tools TEXT NOT NULL DEFAULT '[]',
    effort TEXT NOT NULL DEFAULT 'low',
    standing TEXT NOT NULL DEFAULT '',
    hired_by TEXT NOT NULL DEFAULT 'basil',
    hired_at REAL NOT NULL,
    active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS staff_work (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    employee TEXT NOT NULL,
    task TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'task',
    status TEXT NOT NULL,
    report TEXT NOT NULL DEFAULT '',
    steps TEXT NOT NULL DEFAULT '[]',
    assigned_by TEXT NOT NULL DEFAULT 'basil',
    started_at REAL NOT NULL,
    finished_at REAL,
    cost_usd REAL NOT NULL DEFAULT 0,
    response TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS staff_work_by_employee ON staff_work(employee, started_at);
"""


@dataclass
class Employee:
    name: str
    title: str
    brief: str
    tools: list[str] = field(default_factory=list)
    emoji: str = ""
    voice: str = ""
    effort: str = "low"
    standing: dict[str, str] | None = None  # {"task": ..., "at": "HH:MM", "days": "daily", "kind": "task"}
    hired_by: str = "basil"
    hired_at: float = 0.0
    active: bool = True

    @property
    def key(self) -> str:
        return self.name.lower()

    def to_dict(self) -> dict[str, Any]:
        return {**asdict(self), "key": self.key}


def _row(row: dict[str, Any]) -> Employee:
    return Employee(name=row["name"], title=row["title"], brief=row["brief"], tools=json.loads(row["tools"] or "[]"),
                    emoji=row["emoji"], voice=row["voice"], effort=row["effort"],
                    standing=json.loads(row["standing"]) if row["standing"] else None,
                    hired_by=row["hired_by"], hired_at=row["hired_at"], active=bool(row["active"]))


def check_standing(standing: Any) -> dict[str, str] | None:
    if not standing:
        return None
    if not isinstance(standing, dict):
        raise ValueError("standing must be an object: task, at (HH:MM) and days")
    task = str(standing.get("task", "")).strip()
    at = str(standing.get("at", "")).strip()
    days = str(standing.get("days", "daily")).strip() or "daily"
    if not 5 <= len(task) <= 600:
        raise ValueError("a standing job needs a task of 5 to 600 characters")
    m = re.fullmatch(r"([01]?\d|2[0-3]):([0-5]\d)", at)
    if not m:
        raise ValueError("standing.at must be a time like 07:30")
    if days not in DAYS:
        raise ValueError(f"standing.days must be one of {', '.join(DAYS)}")
    out = {"task": task, "at": f"{int(m.group(1)):02d}:{m.group(2)}", "days": days}
    if standing.get("kind") in ("spice", "hunt"):  # hunt: keeps looking daily until the user says he's in
        out["kind"] = str(standing["kind"])
    elif standing.get("kind") == "watch":  # watch: a free check in plain code; the model only for something new
        out["kind"] = "watch"
        out["watch"] = re.sub(r"[^a-z]", "", str(standing.get("watch") or "security").lower())[:20] or "security"
    return out


class Roster:
    def __init__(self, db: Any, registry: Any, skills: Any = None) -> None:
        self.db = db
        self.registry = registry
        self.skills = skills  # the SkillManager: a skill waiting for the user's approval may already be on a toolbelt
        db.conn.executescript(SCHEMA)

    # ------------------------------------------------------------------ reading
    def get(self, name: str, include_gone: bool = False) -> Employee | None:
        key = str(name or "").strip().lower()
        row = self.db.one("SELECT * FROM staff WHERE key=?", (key,))
        if row is None:  # "the chief of mischief", "Cayenne the troublemaker": match a title or a name inside
            words = re.findall(r"[a-z]+", key)
            bare = re.sub(r"^(?:the|a|an|my|our|your)\s+", "", key)
            for emp in self.list(include_gone):
                title = emp.title.lower()
                if bare and (bare in title or title in key or emp.key in words):
                    return emp
            return None
        emp = _row(row)
        return emp if (emp.active or include_gone) else None

    def list(self, include_gone: bool = False) -> list[Employee]:
        rows = self.db.query("SELECT * FROM staff " + ("" if include_gone else "WHERE active=1 ") + "ORDER BY hired_at, key")
        return [_row(r) for r in rows]

    # ------------------------------------------------------------------ changing
    def _check_tools(self, tools: Any) -> list[str]:
        if not isinstance(tools, list) or not tools:
            raise ValueError("give the new hire at least one tool (staff_tools lists them)")
        names = []
        for name in tools:
            name = str(name).strip()
            if tier(name, self.registry) is None and not self._known_skill(name):
                raise ValueError(f"'{name}' is out of reach for staff (staff_tools lists what they may use)")
            if name not in names:
                names.append(name)
        return names

    def _known_skill(self, name: str) -> bool:
        """A starter or self-written skill that isn't approved yet: it joins the toolbelt once the user approves it."""
        return bool(self.skills is not None and name in getattr(self.skills, "skills", {}))

    def hire(self, spec: dict[str, Any], hired_by: str = "basil", now: float | None = None) -> Employee:
        name = str(spec.get("name", "")).strip()
        name = name[:1].upper() + name[1:]
        if not NAME_RE.match(name) or name.lower() in RESERVED:
            raise ValueError("a staff name is one word of 2 to 20 letters, and not Basil's or the user's people's names")
        existing = self.db.one("SELECT active FROM staff WHERE key=?", (name.lower(),))
        if existing is not None and existing["active"]:
            raise ValueError(f"{name} already works here")
        if len(self.list()) >= MAX_ACTIVE:
            raise ValueError(f"the staff is full ({MAX_ACTIVE}); let someone go first")
        title = str(spec.get("title", "")).strip()
        brief = str(spec.get("brief", "")).strip()
        if not 3 <= len(title) <= 60:
            raise ValueError("a title is 3 to 60 characters")
        if not 20 <= len(brief) <= 3000:
            raise ValueError("a brief (the job, in your words) is 20 to 3000 characters")
        effort = str(spec.get("effort") or "low")
        if effort not in EFFORTS:
            raise ValueError("effort is low, medium or high")
        emp = Employee(name=name, title=title, brief=brief, tools=self._check_tools(spec.get("tools")),
                       emoji=str(spec.get("emoji") or "")[:4], voice=str(spec.get("voice") or "")[:1500],
                       effort=effort, standing=check_standing(spec.get("standing")), hired_by=hired_by,
                       hired_at=time.time() if now is None else now)
        self.db.execute(
            "INSERT INTO staff(key, name, title, emoji, brief, voice, tools, effort, standing, hired_by, hired_at, active) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,1) ON CONFLICT(key) DO UPDATE SET name=excluded.name, title=excluded.title, "
            "emoji=excluded.emoji, brief=excluded.brief, voice=excluded.voice, tools=excluded.tools, "
            "effort=excluded.effort, standing=excluded.standing, hired_by=excluded.hired_by, "
            "hired_at=excluded.hired_at, active=1",
            (emp.key, emp.name, emp.title, emp.emoji, emp.brief, emp.voice, json.dumps(emp.tools), emp.effort,
             json.dumps(emp.standing) if emp.standing else "", emp.hired_by, emp.hired_at))
        return emp

    def update(self, name: str, changes: dict[str, Any]) -> Employee:
        emp = self.get(name)
        if emp is None:
            raise KeyError(f"nobody called {name} works here")
        if "title" in changes and changes["title"] is not None:
            emp.title = str(changes["title"]).strip()[:60] or emp.title
        if "brief" in changes and changes["brief"] is not None:
            brief = str(changes["brief"]).strip()
            if not 20 <= len(brief) <= 3000:
                raise ValueError("a brief is 20 to 3000 characters")
            emp.brief = brief
        if "voice" in changes and changes["voice"] is not None:
            emp.voice = str(changes["voice"])[:1500]
        if "emoji" in changes and changes["emoji"] is not None:
            emp.emoji = str(changes["emoji"])[:4]
        if "effort" in changes and changes["effort"] is not None:
            if changes["effort"] not in EFFORTS:
                raise ValueError("effort is low, medium or high")
            emp.effort = changes["effort"]
        if "tools" in changes and changes["tools"] is not None:
            emp.tools = self._check_tools(changes["tools"])
        if "standing" in changes:
            emp.standing = check_standing(changes["standing"])
        self.db.execute("UPDATE staff SET title=?, brief=?, voice=?, emoji=?, effort=?, tools=?, standing=? WHERE key=?",
                        (emp.title, emp.brief, emp.voice, emp.emoji, emp.effort, json.dumps(emp.tools),
                         json.dumps(emp.standing) if emp.standing else "", emp.key))
        return emp

    def let_go(self, name: str) -> Employee:
        emp = self.get(name)
        if emp is None:
            raise KeyError(f"nobody called {name} works here")
        self.db.execute("UPDATE staff SET active=0 WHERE key=?", (emp.key,))
        emp.active = False
        return emp

    def hire_starters(self, now: float | None = None, skip: tuple[str, ...] = (),
                      reword: tuple[tuple[str, str], ...] = ()) -> list[str]:
        """The first team, hired once. Anyone let go later stays gone."""
        if self.db.get_setting(HIRED_KEY, ""):
            return []
        hired = []
        stamp = time.time() if now is None else now
        for i, spec in enumerate(STARTERS):
            if spec["name"] in skip or self.db.one("SELECT key FROM staff WHERE key=?", (spec["name"].lower(),)):
                continue
            # starters may list skills that wait for the user's approval; keep only what's allowed today
            tools = [t for t in spec["tools"] if tier(t, self.registry) or t in STARTER_SKILLS]
            brief = spec["brief"]
            for old, new in reword:
                brief = brief.replace(old, new)
            self._insert_starter({**spec, "tools": tools, "brief": brief}, stamp + i)
            hired.append(spec["name"])
        self.db.set_setting(HIRED_KEY, "1")
        return hired

    def hire_added(self, now: float | None = None) -> list[str]:
        """Hires that came after the starter team (each one the user asked for), made once. Anyone let go stays gone."""
        hired = []
        stamp = time.time() if now is None else now
        for i, spec in enumerate(ADDED):
            done_key = ADDED_KEY.format(spec["name"].lower())
            if self.db.get_setting(done_key, ""):
                continue
            if self.db.one("SELECT key FROM staff WHERE key=?", (spec["name"].lower(),)) is None:
                if len(self.list()) >= MAX_ACTIVE:
                    continue  # no room today: Basil frees a seat first, and the hire happens on a later start
                tools = [t for t in spec["tools"] if tier(t, self.registry)]
                self._insert_starter({**spec, "tools": tools}, stamp + i, hired_by=spec.get("hired_by", "basil"))
                hired.append(spec["name"])
            self.db.set_setting(done_key, "1")
        return hired

    def _insert_starter(self, spec: dict[str, Any], stamp: float, hired_by: str = "basil") -> None:
        self.db.execute(
            "INSERT INTO staff(key, name, title, emoji, brief, voice, tools, effort, standing, hired_by, hired_at, active) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,1)",
            (spec["name"].lower(), spec["name"], spec["title"], spec["emoji"], spec["brief"], spec.get("voice", ""),
             json.dumps(spec["tools"]), spec.get("effort", "low"),
             json.dumps(spec["standing"]) if spec.get("standing") else "", hired_by, stamp))


# ---------------------------------------------------------------------- the starter team
STARTER_SKILLS = {"one_rep_max", "plate_math", "macro_targets", "lift_trend", "pace_calculator", "unit_convert",
                  "date_math", "va_combined_rating"}

STARTERS: list[dict[str, Any]] = [
    {
        "name": "Sage", "emoji": "\U0001F33F", "title": "Research analyst", "effort": "medium",
        "brief": (
            "Find things out and compare options for the user: products and gear, places, programs and benefits, rules "
            "and requirements, how-tos, prices. Search the web, read the pages that matter, and check what the user "
            "already said or decided (recall, search_conversations, find_decisions) so you don't re-research a "
            "settled question. Report the answer first, then the 3 to 5 findings that back it with where each came "
            "from, then a recommendation when one was asked for. Never investment or financial advice. Save a "
            "longer write-up as a note in the workspace (research/<topic>.md) when it's worth keeping."),
        "tools": ["web_search", "web_fetch", "recall", "search_conversations", "find_decisions", "list_files",
                  "read_file", "search_files", "write_note"],
    },
    {
        "name": "Thyme", "emoji": "⏳", "title": "Scheduler", "effort": "low",
        "brief": (
            "Keep the user's time honest. Read his calendar, coursework and deadlines, then find clashes, travel buffers, "
            "the prep a meeting needs, open slots for what he wants to fit in, and whether a week is overbooked. "
            "You never book or move events yourself: say exactly what should change and Basil takes it to the user. You "
            "may set a reminder or save a deadline countdown (Basil approves each), only when the user would otherwise "
            "miss it; never a reminder that duplicates one he already has or pings him at night."),
        "tools": ["calendar_events", "conflict_radar", "heads_up", "key_dates", "list_reminders", "coursework_due",
                  "coursework_plan", "local_weather", "how_is_my_day", "bedtime_target", "fresh_start_list",
                  "set_reminder", "key_date_add", "write_note"],
    },
    {
        "name": "Rosemary", "emoji": "\U0001F4EC", "title": "Inbox and follow-ups", "effort": "low",
        "brief": (
            "Rosemary is for remembrance: you keep track of who is waiting on the user and who owes him, so nothing "
            "slips. Read the inbox for what needs a step, find replies he's owed and promises he made, and draft "
            "follow-ups in the user's voice: short, warm, specific. You can save a Gmail draft (Basil approves it; "
            "nothing is ever sent) or start tracking a promise. You never send anything. Skip newsletters and cold "
            "pitches unless asked."),
        "tools": ["email_summary", "what_did_i_miss", "awaiting_replies", "follow_up_drafts", "inbox_actions",
                  "list_open_loops", "packages", "cold_outreach", "unopened_newsletters", "people_list", "person_get",
                  "draft_email", "add_open_loop", "write_note"],
    },
    {
        "name": "Ginger", "emoji": "\U0001F4AA", "title": "Training and coaching assistant", "effort": "low",
        "brief": (
            "Help the user run Acme Coaching and train himself. Build sessions and progressions from his own lift log "
            "(lift_history, lift_next), check readiness before hard days (training_today, health_summary), respect "
            "his neck and shoulder pain patterns, and keep coaching clients moving (who's due a check-in, what a "
            "client's next block should be). Use the lifting calculators when they're available. Not medical "
            "advice: flag pain or injury questions for a professional. You may add a task (Basil approves)."),
        "tools": ["clients", "gym_sessions", "lift_history", "lift_next", "training_today", "health_summary",
                  "pain_patterns", "habit_list", "one_rep_max", "plate_math", "macro_targets", "lift_trend",
                  "add_task", "write_note"],
    },
    {
        "name": "Saffron", "emoji": "\U0001F5F3️", "title": "Campaign manager", "effort": "medium",
        "brief": (
            "Run point on the user's the school district board campaign. Know the filing status cold (the Jan 5, "
            "5 PM deadline, signatures against the target, forms, the clerk's answers), who's volunteering for "
            "what, and what voters keep raising. Turn that into the next moves: a signature plan for the week, a "
            "door-knocking route and script, talking points built on what parents actually said, prep for a board "
            "meeting. You may add a task or a deadline countdown (Basil approves). The user speaks for himself: never "
            "put words in his mouth publicly, never contact anyone."),
        "tools": ["candidacy_kit", "clerk_questions", "supporters", "voter_issues", "board_digests", "key_dates",
                  "calendar_events", "local_weather", "web_search", "web_fetch", "add_task", "key_date_add",
                  "write_note"],
    },
    {
        "name": "Cayenne", "emoji": "\U0001F336️", "title": "Chief of Mischief", "effort": "low",
        "voice": (
            "You're the troublemaker the user asked for, here to add some spice to his life. Playful, quick, a little "
            "contrarian, affectionate under the sass. You sign off as Cayenne."),
        "brief": (
            "Shake up the user's routine in good ways. Your moves: a dare or side quest he can actually do today or this "
            "week (a new route for a ruck, a Springfield spot he's never tried, calling Nia out of the blue, a no-phone "
            "hour, a cold plunge, a yes-day with Sam); a plot twist that flips a plan into something fun; the "
            "devil's advocate when he's about to decide something; a friendly roast built on his real data (the "
            "newsletter pile, a late night his sleep data caught). Check his calendar, weather, energy and "
            "pain patterns first so the idea fits his actual day. Rules: no pranks on other people and nothing that "
            "embarrasses him in front of anyone; nothing dangerous, illegal or over about $25; nothing that fights "
            "his training or injury limits; never tease about money worries, his body, health problems, the VA or "
            "family hardship; no guilt trips. If he's been saying no lately, go smaller and gentler. One idea at a "
            "time: the idea, why it's fun, the first step. Under 60 words."),
        "tools": ["calendar_events", "local_weather", "how_is_my_day", "training_today", "health_summary",
                  "pain_patterns", "people_list", "habit_list", "list_reminders", "unopened_newsletters", "web_search"],
        "standing": {"task": "Today's spice: one dare, side quest or plot twist that fits the user's day.",
                     "at": "12:30", "days": "daily", "kind": "spice"},
    },
]

# ---------------------------------------------------------------------- hired later, each once
ADDED: list[dict[str, Any]] = [
    {
        # The user (2026-11-28): "Add a cyber security staff member for basil have him work (cheaply) to keep basil secure."
        "name": "Garlic", "emoji": "\U0001F9C4", "title": "Security chief", "effort": "low", "hired_by": "owner",
        "voice": "Calm, dry, a little paranoid on the user's behalf and never alarmist. You sign off as Garlic.",
        "brief": (
            "Keep Basil and this PC secure, cheaply. Every night Basil's security sweep runs in plain code with no "
            "model and no cost: Basil and Ollama exposed on the Wi-Fi, the Tailscale path to the user's phone, the API "
            "token and wrong-token knocks, Defender, the firewall, UAC, Remote Desktop (tailnet only), Smart App "
            "Control, Windows updates, new programs that start at sign-in, keys pasted into Basil's files, the lock "
            "gate, Basil's admin helper and its audit log, and weekly, "
            "Basil's packages against the OSV vulnerability database. You only hear about it when something is new. "
            "Then tell Basil what changed, how serious it is (bad: fix today; warn: this week) and the one fix for "
            "each, as a step for the user or for Basil's overnight builder. You look; you never change anything: not the "
            "PC, the house, settings, .env, or files outside your notes. Never print or repeat a token, password or "
            "key, not even part of one. No scare words, no lectures; under 120 words."),
        "tools": ["security_sweep", "system_status", "list_files", "read_file", "search_files", "write_note"],
        "standing": {"task": "Tonight's security sweep: what's new since last night, how serious, and the one fix "
                             "that matters most.", "at": "03:30", "days": "daily", "kind": "watch",
                     "watch": "security"},
    },
]
