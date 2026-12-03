"""Capability map (BACKLOG §23): everything Basil can do, grouped by mission, with the words to ask for each.

Built from Basil's own record of what shipped (CHANGELOG_AUTO.md): every shipped entry with a "Try:" phrase is a
capability, named by its heading and explained by the entry's first sentence. Each is filed under the mission its
words point at (the same plain keyword matching the reading list uses), or "Everyday" when none does. Newest
entry wins when an item shipped in slices. Plain code, read-only, cached until the changelog changes.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from .network import MISSION_NAMES
from .reading import mission_of

HEAD = re.compile(r"^### \d{4}-\d{2}-\d{2} \d{2}:\d{2} · (?:BUILD|RESEARCH|AUDIT) · (?P<name>.+?) \((?P<id>[\w-]+)\) · "
                  r"(?P<status>shipped|failed|partial)\s*$")
TRY = re.compile(r"^- Try:\s*[\"“](?P<say>[^\"”]{3,120})[\"”]")
EVERYDAY = "Everyday"

# Sound, speakers and stations are everyday plumbing, whatever the entry's words lean on ("lifting playlist" isn't
# Coaching). Checked against the item id and name before the keyword matching.
_PLUMBING = re.compile(r"spotify|bluetooth|edifier|music|playlist|speaker|audio|emeet|station|net-watch|wake", re.I)
# Items the keyword rules file oddly, pinned by id (an id that no longer ships is simply never seen).
MISSION_PINS = {
    "23-capability-map": "", "23-night-shift": "", "23-accountability-with-receipts": "",
    "23-draft-factory": "school-board", "5-bodyweight-progression": "strength",
}

# Abilities older than the changelog's Try lines: the instant commands (basil/cos/instant.py), answered in code.
# ``needs`` says honestly what one waits on, so the map never promises lights before there's a house to switch.
BUILTINS: tuple[dict[str, str], ...] = (
    {"id": "builtin-time", "name": "Time and date", "say": "Basil, what time is it?",
     "what": "The time or the date, answered instantly with no model call.", "mission": ""},
    {"id": "builtin-timers", "name": "Timers", "say": "Basil, set a timer for 10 minutes",
     "what": "Set, check (\"how long left?\") or cancel timers, by name if you like.", "mission": ""},
    {"id": "builtin-reminders", "name": "Reminders", "say": "Basil, remind me at 4 to call the clerk",
     "what": "\"Remind me in/at … to …\": Basil tells you when it's time, on whichever screen you're near.",
     "mission": ""},
    {"id": "builtin-tasks", "name": "Tasks", "say": "Basil, add order the furnace filter to my tasks",
     "what": "Drops a task on your board in one breath.", "mission": ""},
    {"id": "builtin-lights", "name": "Lights", "say": "Basil, dim the living room lights to 30%",
     "what": "Lights on, off or dimmed by room or everywhere.", "mission": "maple-ave",
     "needs": "Home Assistant at Maple Ave"},
    {"id": "builtin-thermostat", "name": "Thermostat", "say": "Basil, set the heat to 68",
     "what": "Sets the thermostat.", "mission": "maple-ave", "needs": "Home Assistant at Maple Ave"},
)


def _say_key(say: str) -> str:
    """"Hey Basil, what time is it?" and "Basil, what time is it" are the same ask."""
    t = re.sub(r"^(?:hey |ok )?basil[, ]*", "", say.strip().lower())
    return re.sub(r"[^a-z0-9 ]", "", t).strip()


def _mission(item_id: str, name: str, what: str) -> str:
    if item_id in MISSION_PINS:
        return MISSION_PINS[item_id]
    if _PLUMBING.search(f"{item_id} {name}"):
        return ""
    return mission_of(f"{name} {what}") or ""


def parse(text: str) -> list[dict[str, str]]:
    """Shipped capabilities with a Try phrase, newest first, one per item id and one per phrase."""
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    said: set[str] = set()
    for block in re.split(r"\n(?=### )", text or ""):
        lines = block.strip().splitlines()
        m = HEAD.match(lines[0]) if lines else None
        if not m or m["status"] == "failed":
            continue
        say = next((t["say"].strip() for t in (TRY.match(ln) for ln in lines[1:]) if t), "")
        if not say or m["id"] in seen:
            continue
        seen.add(m["id"])
        key = _say_key(say)
        if not key or key in said:  # a bare "Hey Basil", or a phrase a newer entry already shows
            continue
        said.add(key)
        what = next((ln.strip() for ln in lines[1:] if ln.strip() and not ln.startswith("- ")), "")
        name = m["name"].split(":")[0].strip()
        out.append({"id": m["id"], "name": name, "say": say, "what": what[:240],
                    "mission": _mission(m["id"], m["name"], what)})
    return out


def with_builtins(caps: list[dict[str, str]]) -> list[dict[str, str]]:
    """The changelog's capabilities plus the older built-ins whose ask isn't already on the map."""
    said = {_say_key(c["say"]) for c in caps}
    return caps + [dict(b) for b in BUILTINS if _say_key(b["say"]) not in said]


def group(caps: list[dict[str, str]]) -> list[dict[str, Any]]:
    order = list(MISSION_NAMES) + [""]
    groups = []
    for mid in order:
        items = [c for c in caps if c["mission"] == mid]
        if items:
            groups.append({"mission": mid, "name": MISSION_NAMES.get(mid, EVERYDAY), "count": len(items),
                           "items": items})
    return groups


class CapabilityMap:
    def __init__(self, changelog: Path) -> None:
        self.path = Path(changelog)
        self._cache: tuple[float, list[dict[str, str]]] | None = None

    def capabilities(self) -> list[dict[str, str]]:
        try:
            mtime = self.path.stat().st_mtime
        except OSError:
            return []
        if self._cache is None or self._cache[0] != mtime:
            self._cache = (mtime, with_builtins(parse(self.path.read_text(encoding="utf-8", errors="replace"))))
        return self._cache[1]

    def view(self, mission: str = "") -> dict[str, Any]:
        groups = group(self.capabilities())
        if mission:
            key = mission.lower()
            groups = [g for g in groups if key in (g["mission"] + " " + g["name"]).lower()]
        total = sum(g["count"] for g in groups)
        line = (f"{total} things you can ask for: " + "; ".join(f"{g['name']} {g['count']}" for g in groups) + "."
                if groups else "Nothing on the map for that yet.")
        return {"groups": groups, "total": total, "line": line}

    # "what can you do?" / "what can you do for the campaign?": answered in code, one breath, no model call.
    # "what can you do on your own?" is the autonomy ladder's question and is left alone.
    _ASK = re.compile(r"^what (?:else )?can you do(?: for (?:me(?: with)?|my|the) ?(?P<about>[\w' -]{0,40}))?\??$",
                      re.I)
    _ABOUT = {"campaign": "school", "election": "school", "board": "school", "school": "school",
              "business": "coaching", "coaching": "coaching", "clients": "coaching", "house": "maple",
              "home": "maple", "maple": "maple", "move": "maple", "gym": "strength", "training": "strength",
              "lifting": "strength", "strength": "strength", "workouts": "strength"}

    def spoken(self, about: str = "") -> str:
        key = next((v for k, v in self._ABOUT.items() if re.search(rf"\b{k}", about.lower())), "")
        if about.strip() and not key:
            return "Nothing on the map for that yet. " + self.view()["line"]
        view = self.view(key)
        if not view["groups"]:
            return "Nothing on the map for that yet."
        if key:
            g = view["groups"][0]
            ready = [c for c in g["items"] if not c.get("needs")][:3]
            tries = "; ".join(f"“{c['say'].removeprefix('Basil, ').rstrip('.')}”" for c in ready)
            n = g["count"]
            return f"{n} thing{'s' if n != 1 else ''} for {g['name']}. Try {tries}." if tries else view["line"]
        return view["line"] + " Ask me what I can do for any one of them."

    async def instant(self, t: str, person: bool) -> tuple[str, str] | None:
        m = self._ASK.match(" ".join(str(t or "").split()).strip(" ,.!"))
        if not m:
            return None
        return self.spoken(m["about"] or ""), "capability_map"


def register_capability_map_tools(registry: Any, cmap: CapabilityMap) -> None:
    from ..skills.registry import Tool, obj_schema

    async def capability_map(a: dict[str, Any], c: Any) -> Any:
        return cmap.view(str(a.get("mission") or ""))

    registry.register(Tool(
        "capability_map", "Everything Basil can do, grouped by mission (school board, coaching, Maple Ave, "
                          "strength, everyday), each with the words to ask for it. Optional mission filters.",
        obj_schema({"mission": {"type": "string"}}), capability_map, category="info", timeout_s=10))
