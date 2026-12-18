"""Fresh Start: The user's move-in and business-launch checklist.

The plan lives in a YAML file (``data/fresh_start.yaml``, personal and git-ignored) so it can be edited
by hand; progress (done/skipped) is stored separately in the settings table, keyed by each item's
stable ``key``, so rewording an item never loses progress. Every item carries a *first physical
action* because a vague task is the one that never gets started.
"""
from __future__ import annotations

import json
import logging
import re
import time
from datetime import date, datetime
from pathlib import Path
from typing import Any, Callable

import yaml

from ..db import Database
from ..localpack import PACK, L
from ..relative_days import shift_relative
from ..skills.registry import Tool, ToolContext, ToolRegistry, obj_schema

log = logging.getLogger(__name__)

STATUSES = ("todo", "done", "skipped")
_SETTING = "fresh_start_status"
_EXTRA = "fresh_start_extra"
_EXTRA_KEY = re.compile(r"x(\d{13})")  # add_item's keys carry the moment they were made, in milliseconds
EXTRA_PHASE = "From your inbox"
# libyaml's C loader when it's there (several times faster), the pure-Python one otherwise; both are safe loaders
_YamlLoader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)

# your town zoning (Urban Neighborhood District), from the Village's email: a home occupation may
# use at most 25% of the dwelling's total square footage, garage and basement included. Over that, it
# needs a $300 conditional use permit (public hearing, Planning Commission and Village Board).
HOME_OCCUPATION_SHARE = 0.25
HOUSE_FINISHED_SQFT = 1008  # from the 2026 listing: all above ground, slab, no basement
CONDITIONAL_USE_FEE = 300


def home_occupation_check(garage_sqft: float, gym_sqft: float | None = None,
                          house_sqft: float = HOUSE_FINISHED_SQFT) -> dict[str, Any]:
    """Does a home gym of ``gym_sqft`` (default: the whole garage) fit your town's 25% rule?"""
    if garage_sqft <= 0 or house_sqft <= 0:
        raise ValueError("square footage must be positive")
    gym = garage_sqft if gym_sqft is None else gym_sqft
    if gym <= 0 or gym > garage_sqft + house_sqft:
        raise ValueError("the gym area must be positive and fit inside the house plus garage")
    total = house_sqft + garage_sqft
    limit = round(total * HOME_OCCUPATION_SHARE, 1)
    fits = gym <= limit
    side = int(limit ** 0.5)
    if fits:
        verdict = (f"Fits: {gym:g} sq ft of gym is under the {limit:g} sq ft limit (25% of {total:g}). "
                   "No permit or fee, as long as the rest of the home-occupation code is met.")
    else:
        verdict = (f"Over: {gym:g} sq ft of gym is more than the {limit:g} sq ft limit (25% of {total:g}). "
                   f"Either mark out a gym zone of at most {limit:g} sq ft (about {side} x {side} ft) "
                   f"or apply for the ${CONDITIONAL_USE_FEE} conditional use permit.")
    return {"house_sqft": house_sqft, "garage_sqft": garage_sqft, "gym_sqft": gym, "total_sqft": total,
            "limit_sqft": limit, "fits": fits, "over_by_sqft": round(max(0.0, gym - limit), 1),
            "verdict": verdict,
            "verify": L("Confirm with the Village (the village clerk)") + " whether the detached garage counts "
                      "and whether a marked-off zone is acceptable."}


def _parse_date(value: Any) -> date | None:
    if isinstance(value, date):
        return value
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value)).date()
    except ValueError:
        return None


_FILLER = {"the", "and", "for", "with", "get", "got", "put", "have", "has", "did", "done", "your", "mine", "new",
           "mark", "start", "step", "thing", "that", "this", "just", "already"}


def _real_words(text: str) -> set[str]:
    """The words that say which step: lower case, no filler, a plural counted as its singular."""
    found = re.findall(r"[a-z0-9]+", str(text or "").lower().replace("_", " "))
    return {w[:-1] if len(w) > 3 and w.endswith("s") else w for w in found if len(w) > 2 and w not in _FILLER}


class FreshStart:
    def __init__(self, path: str | Path, db: Database, bus: Any = None,
                 today_fn: Callable[[], date] = date.today, time_fn: Callable[[], float] = time.time) -> None:
        self.path = Path(path)
        self.db = db
        self.bus = bus
        self._today = today_fn
        self._time = time_fn
        self._cache: tuple[tuple[int, int], dict[str, Any]] | None = None

    # ---------------------------------------------------------------- plan + status
    def _file(self) -> dict[str, Any]:
        """The YAML plan, parsed once and re-read only when the file changes (one snapshot asks ~6 times)."""
        try:
            st = self.path.stat()
        except OSError:
            return {}
        stamp = (st.st_mtime_ns, st.st_size)
        if self._cache is not None and self._cache[0] == stamp:
            return self._cache[1]
        data: dict[str, Any] = {}
        try:
            loaded = yaml.load(self.path.read_text(encoding="utf-8"), Loader=_YamlLoader) or {}
            data = loaded if isinstance(loaded, dict) else {}
        except (OSError, yaml.YAMLError):
            log.exception("could not read the Fresh Start plan at %s", self.path)
        self._cache = (stamp, data)
        return data

    def _plan(self) -> dict[str, Any]:
        data = self._file()
        extra = self._extra()
        if extra:
            data = {**data, "items": list(data.get("items") or []) + extra}
            phases = list(data.get("phases") or [])
            if EXTRA_PHASE not in phases:
                data["phases"] = phases + [EXTRA_PHASE]
        return data

    def _extra(self) -> list[dict[str, Any]]:
        try:
            raw = json.loads(self.db.get_setting(_EXTRA, "[]") or "[]")
        except json.JSONDecodeError:
            raw = []
        return raw if isinstance(raw, list) else []

    async def add_item(self, title: str, first_action: str, why: str = "", due: str = "", link: str = "",
                       minutes: int = 0, source: str = "") -> dict[str, Any]:
        """Add a step the plan file doesn't have (e.g. one approved from the inbox). Stored in the database."""
        title, first_action = title.strip(), first_action.strip()
        if not title or not first_action:
            raise ValueError("a step needs a title and a first physical action")
        if due and _parse_date(due) is None:
            raise ValueError("due must be a date like 2026-12-03")
        extra = self._extra()
        key = f"x{int(self._time() * 1000)}"
        extra.append({"key": key, "phase": EXTRA_PHASE, "title": title[:200], "first_action": first_action[:400],
                      "why": why[:600], "due": due, "link": link[:500], "minutes": int(minutes or 0),
                      "source": source[:200]})
        self.db.set_setting(_EXTRA, json.dumps(extra))
        item = next(i for i in self.items() if i["key"] == key)
        if self.bus is not None:
            await self.bus.publish("freshstart.changed", {"item": item, "progress": self.progress(),
                                                          "next": self.next()})
        return item

    def _status(self) -> dict[str, dict[str, Any]]:
        try:
            raw = json.loads(self.db.get_setting(_SETTING) or "{}")
        except json.JSONDecodeError:
            raw = {}
        return raw if isinstance(raw, dict) else {}

    @property
    def available(self) -> bool:
        return bool(self._plan().get("items"))

    def items(self) -> list[dict[str, Any]]:
        plan = self._plan()
        phases = [str(p) for p in plan.get("phases") or []]
        status = self._status()
        today = self._today()
        out: list[dict[str, Any]] = []
        for order, raw in enumerate(plan.get("items") or []):
            if not isinstance(raw, dict) or not raw.get("key") or not raw.get("title"):
                continue
            key = str(raw["key"])
            due = _parse_date(raw.get("due"))
            st = status.get(key, {})
            phase = str(raw.get("phase") or "Other")
            item = {
                "key": key, "phase": phase, "title": str(raw["title"]), "why": str(raw.get("why") or ""),
                "first_action": str(raw.get("first_action") or ""), "link": str(raw.get("link") or ""),
                "verify": str(raw.get("verify") or ""), "minutes": int(raw.get("minutes") or 0),
                "due": due.isoformat() if due else "", "status": st.get("status", "todo"),
                "updated_at": st.get("at"), "order": order,
                "phase_index": phases.index(phase) if phase in phases else len(phases),
            }
            item["days_left"] = (due - today).days if due else None
            item["overdue"] = bool(due and due < today and item["status"] == "todo")
            made = _EXTRA_KEY.fullmatch(key)
            if made:  # a step added later says "tomorrow" as of the day it was added; read it as of today
                written = datetime.fromtimestamp(int(made.group(1)) / 1000).date()
                for field in ("title", "first_action", "why"):
                    item[field] = shift_relative(item[field], written, today)
            out.append(item)
        return out

    def phases(self) -> list[str]:
        seen: list[str] = [str(p) for p in self._plan().get("phases") or []]
        for item in self.items():
            if item["phase"] not in seen:
                seen.append(item["phase"])
        return seen

    def open_items(self) -> list[dict[str, Any]]:
        """To-do items, most pressing first: anything due within a week, then by phase and file order."""
        todo = [i for i in self.items() if i["status"] == "todo"]

        def rank(i: dict[str, Any]) -> tuple[Any, ...]:
            urgent = i["days_left"] is not None and i["days_left"] <= 7
            return (0 if urgent else 1, i["days_left"] if urgent else 0, i["phase_index"], i["order"])

        return sorted(todo, key=rank)

    def next(self) -> dict[str, Any] | None:
        items = self.open_items()
        return items[0] if items else None

    def progress(self) -> dict[str, Any]:
        items = self.items()
        done = sum(1 for i in items if i["status"] == "done")
        skipped = sum(1 for i in items if i["status"] == "skipped")
        return {"done": done, "skipped": skipped, "total": len(items),
                "open": len(items) - done - skipped, "overdue": sum(1 for i in items if i["overdue"])}

    def snapshot(self) -> dict[str, Any]:
        moved = _parse_date(self._plan().get("moved_in"))
        return {"available": self.available, "phases": self.phases(), "items": self.items(),
                "progress": self.progress(), "next": self.next(),
                "moved_in": moved.isoformat() if moved else "",
                "days_in": (self._today() - moved).days if moved else None,
                "place": PACK.get("home_state") or ""}

    def find(self, ref: str) -> dict[str, Any] | None:
        """An item by key, or by the best word overlap with its title (for "I got my license")."""
        ref = (ref or "").strip().lower()
        if not ref:
            return None
        items = self.items()
        for item in items:
            if item["key"].lower() == ref:
                return item
        words = _real_words(ref)
        best, score = None, 0
        for item in items:
            hay = _real_words(f"{item['key']} {item['title']}")
            hits = len(words & hay)
            # whole words, and at least half of what he said: one shared word out of several is another step
            if hits > score and hits * 2 >= len(words):
                best, score = item, hits
        return best

    async def mark(self, key: str, status: str) -> dict[str, Any]:
        if status not in STATUSES:
            raise ValueError(f"status must be one of {STATUSES}")
        item = self.find(key)
        if item is None:
            raise KeyError(f"no Fresh Start item matches {key!r}")
        stored = self._status()
        if status == "todo":
            stored.pop(item["key"], None)
        else:
            stored[item["key"]] = {"status": status, "at": self._time()}
        self.db.set_setting(_SETTING, json.dumps(stored))
        updated = next(i for i in self.items() if i["key"] == item["key"])
        if self.bus is not None:
            await self.bus.publish("freshstart.changed", {"item": updated, "progress": self.progress(),
                                                          "next": self.next()})
        return updated

    # ---------------------------------------------------------------- words
    def muted(self) -> bool:
        """The user said to stop telling them about plan steps ("stop telling me about the fresh start"): then nothing here
        is said unasked (the welcome-home line, the daily move, the brief), and the brain is told to leave it."""
        from . import mutes

        now = datetime.now().astimezone()
        return any("plan" in (m.get("kinds") or []) and not mutes.expired(m, now)
                   for m in mutes.load(self.db) if m.get("type") == "kind")

    def briefing_data(self) -> dict[str, Any] | None:
        if not self.available or self.muted():
            return None
        nxt = self.next()
        due_soon = [{"title": i["title"], "due": i["due"], "days_left": i["days_left"]}
                    for i in self.open_items() if i["days_left"] is not None and i["days_left"] <= 7]
        return {"progress": self.progress(), "due_this_week": due_soon,
                "next": {k: nxt[k] for k in ("title", "first_action", "due", "why")} if nxt else None}

    def one_liner(self) -> str:
        """For status readouts: progress plus the next move, in one breath."""
        if not self.available or self.muted():
            return ""
        p = self.progress()
        nxt = self.next()
        if nxt is None:
            return f"Fresh start plan finished: {p['done']} of {p['total']} done"
        return f"Fresh start {p['done']} of {p['total']} done, next: {nxt['title'][0].lower()}{nxt['title'][1:]}"

    def context_line(self) -> str:
        if not self.available:
            return ""
        if self.muted():
            return ("Fresh Start plan: the user muted plan-step mentions. Don't bring the plan or its next step up unless "
                    "he does; fresh_start_list / fresh_start_mark still work when he asks.")
        p = self.progress()
        nxt = self.next()
        line = f"Fresh Start plan (move-in + business launch): {p['done']}/{p['total']} done"
        if nxt:
            line += f"; next: {nxt['title']} (first move: {nxt['first_action']})"
        return line + ". Use fresh_start_list / fresh_start_mark; mark items done when he says he did one."


class DailyMove:
    """Once a day, push the one next Fresh Start move to the phone and the house.

    ADHD-friendly by design: one item, the first physical action, how long it takes. Never more."""

    def __init__(self, fresh: FreshStart, notifier: Any, clock: Any, db: Database, at: str = "10:00") -> None:
        self.fresh = fresh
        self.notifier = notifier
        self.clock = clock
        self.db = db
        self.at = at
        self._task: Any = None

    def text(self) -> str | None:
        nxt = self.fresh.next()
        if nxt is None:
            return None
        bits = [f"Next step: {nxt['title']}.", f"Start with this: {nxt['first_action']}"]
        if nxt["minutes"]:
            bits.append(f"About {nxt['minutes']} minutes.")
        if nxt["days_left"] is not None and -1 <= nxt["days_left"] <= 7:  # a date long gone isn't news
            bits.append("It's due today." if nxt["days_left"] == 0 else
                        f"It's {-nxt['days_left']} days past its date." if nxt["days_left"] < 0 else
                        f"Due in {nxt['days_left']} days.")
        return " ".join(bits)

    def due(self) -> bool:
        now = self.clock.now()
        hour, minute = (int(x) for x in self.at.split(":"))
        if (now.hour, now.minute) < (hour, minute) or now.hour >= 20:
            return False
        return self.db.get_setting("fresh_start_last_nudge") != now.date().isoformat()

    async def run(self) -> str | None:
        self.db.set_setting("fresh_start_last_nudge", self.clock.now().date().isoformat())
        text = None if self.fresh.muted() else self.text()
        if text:
            nxt = self.fresh.next()  # the phone notification gets a "Done" button for this exact step
            await self.notifier.notify("fresh_start", text, ref={"plan_key": nxt["key"]} if nxt else None)
        return text

    def start(self, interval: float = 60.0) -> None:
        import asyncio

        async def loop() -> None:
            while True:
                try:
                    if self.fresh.available and self.due():
                        await self.run()
                except Exception:  # noqa: BLE001
                    log.exception("Fresh Start daily move failed")
                await asyncio.sleep(interval)

        self._task = asyncio.get_running_loop().create_task(loop(), name="fresh-start-daily")

    async def stop(self) -> None:
        if self._task is not None:
            import asyncio

            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)


def register_fresh_start_tools(registry: ToolRegistry, fresh: FreshStart) -> None:
    async def fresh_start_list(a: dict[str, Any], c: ToolContext) -> Any:
        snap = fresh.snapshot()
        if a.get("open_only", True):
            snap["items"] = fresh.open_items()
        return snap

    async def fresh_start_mark(a: dict[str, Any], c: ToolContext) -> Any:
        item = await fresh.mark(a["item"], a.get("status", "done"))
        return {"item": item, "progress": fresh.progress(), "next": fresh.next()}

    async def check_home_occupation(a: dict[str, Any], c: ToolContext) -> Any:
        return home_occupation_check(float(a["garage_sqft"]), a.get("gym_sqft"),
                                     float(a.get("house_sqft") or HOUSE_FINISHED_SQFT))

    registry.register(Tool("fresh_start_list", L("the user's Fresh Start checklist for the move to your town and ")
                           + L("launching Acme Coaching: each item has why,") + " a first physical action, due date and "
                           "status. Lead with the next item's first action.",
                           obj_schema({"open_only": {"type": "boolean"}}), fresh_start_list, category="tasks"))
    registry.register(Tool("fresh_start_mark", "Mark a Fresh Start item done, skipped, or back to todo. 'item' is "
                           "its key or a few words from its title.",
                           obj_schema({"item": {"type": "string", "minLength": 2},
                                       "status": {"type": "string", "enum": list(STATUSES)}}, ["item"]),
                           fresh_start_mark, category="tasks"))
    registry.register(Tool("check_home_occupation", "Check a home gym against your town's home-occupation rule "
                           "(business use at most 25% of house + garage square footage, else a $300 conditional use "
                           "permit). gym_sqft defaults to the whole garage.",
                           obj_schema({"garage_sqft": {"type": "number", "exclusiveMinimum": 0},
                                       "gym_sqft": {"type": "number", "exclusiveMinimum": 0},
                                       "house_sqft": {"type": "number", "exclusiveMinimum": 0}}, ["garage_sqft"]),
                           check_home_occupation, category="tasks"))
