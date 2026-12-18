"""The tool router: each local turn is offered the 5 to 10 tools that fit what was asked, not the whole toolbelt
(Dec 8, JARVIS research round 1: "prune the catalog to the top 5-10 relevant tools before any LLM call").

A small local model picks the right tool more often, and reads its prompt faster, with fewer schemas in front of it.
No model and no embeddings: a word list (``CUES``: "lamp" and "dim" mean the lights, "alarm" means a reminder) plus
plain word overlap with each tool's name and description, rarer words counting more. Tools used in the last few
turns of the conversation get a lift, so "turn it off" after "kitchen light on" still finds the lights. When nothing
matches, the everyday ones (``FILL``: the house, the lights, reminders, timers) fill it up to ``ROUTE_MIN``.

The router only chooses among the tools the turn may use (``LocalEngine.turn``: offline, no cloud tools; the compact
tier, FAST_TOOLS). It never adds one. ``BASIL_TOOL_ROUTER=0`` turns it off.

Since Dec 14 an online local turn is pruned from the whole toolbelt instead (``brain/prune.py``, which reuses the
cue words here). The router still serves offline turns and turns with ``BASIL_TOOL_PRUNING=0``.
"""
from __future__ import annotations

import math
import os
import re
from typing import Any, Iterable

ROUTE_MIN = 5
ROUTE_MAX = 10

# a word the user says -> the tools it points at
_CUE_LIST: dict[tuple[str, ...], tuple[str, ...]] = {
    ("light", "lights", "lamp", "lamps", "dim", "dimmer", "bright", "brighter", "brightness", "darker", "color",
     "colour", "bulb", "lit"): ("set_light", "get_house_state"),
    ("door", "doors", "lock", "locks", "locked", "unlocked", "garage", "thermostat", "temperature", "motion",
     "sensor", "house", "open", "closed", "heat", "heating"): ("get_house_state",),
    ("mode", "night", "away", "goodnight", "bedtime", "leaving"): ("set_house_mode", "get_house_state"),
    ("timer", "timers", "countdown", "minutes", "seconds"): ("set_timer", "list_reminders", "cancel_reminder"),
    ("remind", "reminder", "reminders", "alarm", "alarms", "wake"): ("set_reminder", "list_reminders",
                                                                    "cancel_reminder"),
    ("cancel", "delete"): ("cancel_reminder", "list_reminders"),
    ("task", "tasks", "todo", "todos", "list"): ("list_tasks", "add_task", "update_task"),
    ("remember", "forget"): ("remember", "recall"),
    ("recall", "told", "said", "decided", "talked", "mentioned"): ("recall", "search_conversations"),
    ("note", "notes", "jot", "write"): ("write_note",),
    ("focus", "concentrate", "heads", "distractions"): ("focus",),
    ("calendar", "meeting", "meetings", "schedule", "event", "events", "appointment", "appointments", "busy",
     "free"): ("calendar_events", "conflict_radar", "how_is_my_day"),
    ("conflict", "conflicts", "clash", "overlap"): ("conflict_radar",),
    ("weather", "rain", "snow", "forecast", "cold", "hot", "umbrella", "jacket", "outside"): ("local_weather",),
    ("email", "emails", "mail", "inbox"): ("email_summary", "awaiting_replies"),
    ("reply", "replies", "waiting", "answered", "back"): ("awaiting_replies",),
    ("package", "packages", "delivery", "deliveries", "shipping", "arriving", "order"): ("packages",),
    ("sleep", "slept", "steps", "hrv", "weight", "health", "recovery", "recovered"): ("health_summary",
                                                                                    "training_today"),
    ("train", "training", "workout", "lift", "gym", "run"): ("training_today",),
    ("habit", "habits", "streak", "streaks", "meditated"): ("habit_list", "habit_log"),
    ("deadline", "deadlines", "countdown", "dates", "birthday", "birthdays"): ("key_dates", "people_list"),
    ("homework", "assignment", "assignments", "due", "class", "course", "quiz", "essay"): ("coursework_due",),
    ("people", "person", "mom", "dad", "sister", "brother", "friend", "friends", "gift"): ("people_list",
                                                                                      "person_get"),
    ("loop", "loops", "promise", "promised", "owe", "owes"): ("list_open_loops", "add_open_loop"),
    ("missed", "miss", "catch"): ("what_did_i_miss",),
    ("day", "today", "tomorrow", "morning", "afternoon", "evening", "tonight"): ("how_is_my_day",
                                                                                  "calendar_events"),
    ("coming", "upcoming", "know"): ("heads_up",),
    ("staff", "team", "assign", "delegate", "employee"): ("staff_roster", "assign_task"),
    ("kpi", "kpis", "scorecard", "score", "stats"): ("kpi_scorecard",),
    ("undo", "back"): ("undo_last",),
}
CUES: dict[str, tuple[str, ...]] = {}
for _words, _tools in _CUE_LIST.items():
    for _w in _words:
        CUES[_w] = tuple(dict.fromkeys(CUES.get(_w, ()) + _tools))

_STOP = frozenset("a an the and or of to in on at for is are was it its this that my me i you your be do does "
                  "can could would should what whats how when where who which with from by as if any some all up "
                  "please basil hey just now there their them they he she his her our we us use or not no".split())
CUE_WEIGHT = 3.0
NAME_WEIGHT = 2.0
RECENT_WEIGHT = 2.0
# when too few tools matched, these fill the turn first (the everyday voice asks), then the list's own order
FILL = ("get_house_state", "set_light", "set_reminder", "set_timer", "list_reminders", "recall", "set_house_mode")


def enabled() -> bool:
    return os.environ.get("BASIL_TOOL_ROUTER", "1").strip().lower() not in ("0", "off", "false", "no")


def _words(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9]+", (text or "").lower()) if w not in _STOP and len(w) > 1]


def _stem(word: str) -> str:
    for end in ("ing", "ed", "es", "s"):
        if len(word) > len(end) + 2 and word.endswith(end):
            return word[: -len(end)]
    return word


def _name(tool: dict[str, Any]) -> str:
    return str((tool.get("function") or {}).get("name") or "")


def recent_tools(messages: Iterable[dict[str, Any]], turns: int = 6) -> list[str]:
    """Tool names used in the last ``turns`` messages of the conversation (Claude's format), newest first."""
    out: list[str] = []
    for m in list(messages)[-turns:][::-1]:
        content = m.get("content")
        for b in content if isinstance(content, list) else []:
            if isinstance(b, dict) and b.get("type") == "tool_use" and b.get("name") and b["name"] not in out:
                out.append(str(b["name"]))
    return out


def scores(tools: list[dict[str, Any]], text: str, recent: Iterable[str] = ()) -> dict[str, float]:
    """Each tool's fit to ``text``: cue words, then word overlap with its name and description (rarer words
    count more), plus a lift for tools used in the last few turns."""
    asked = _words(text)
    asked_stems = {_stem(w) for w in asked}
    docs: dict[str, tuple[set[str], set[str]]] = {}
    for tool in tools:
        name = _name(tool)
        fn = tool.get("function") or {}
        docs[name] = ({_stem(w) for w in _words(name.replace("_", " "))},
                      {_stem(w) for w in _words(str(fn.get("description") or ""))})
    df: dict[str, int] = {}
    for name_words, desc_words in docs.values():
        for w in name_words | desc_words:
            df[w] = df.get(w, 0) + 1
    n = max(1, len(docs))
    out: dict[str, float] = {}
    for name, (name_words, desc_words) in docs.items():
        score = 0.0
        for w in asked:
            if name in CUES.get(w, ()):
                score += CUE_WEIGHT
        for w in asked_stems:
            idf = math.log(1 + n / df[w]) if w in df else 0.0
            if w in name_words:
                score += NAME_WEIGHT * idf
            elif w in desc_words:
                score += idf
        out[name] = score
    for name in recent:
        if name in out:
            out[name] += RECENT_WEIGHT
    return out


def route(tools: list[dict[str, Any]], text: str, recent: Iterable[str] = (), low: int = ROUTE_MIN,
          high: int = ROUTE_MAX) -> list[dict[str, Any]]:
    """The ``low`` to ``high`` tools (OpenAI format, from ``tools`` only) that best fit ``text``, in their original
    order. A list already that short is returned as it is."""
    if len(tools) <= high:
        return list(tools)
    fit = scores(tools, text, recent)
    ranked = sorted(range(len(tools)), key=lambda i: (-fit[_name(tools[i])], i))
    keep = [i for i in ranked if fit[_name(tools[i])] > 0][:high]
    names = [_name(t) for t in tools]
    fill = [names.index(n) for n in FILL if n in names] + list(range(len(tools)))
    for i in fill:  # too few matched: the everyday tools, then the list's own order, fill it
        if len(keep) >= low:
            break
        if i not in keep:
            keep.append(i)
    return [tools[i] for i in sorted(keep)]
