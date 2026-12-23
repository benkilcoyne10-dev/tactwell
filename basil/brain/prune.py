"""Tool pruning for the local mind (Dec 14, Tactwell 0.2 build plan, item 2): every registered tool is in reach of a
local model, but a turn's prompt carries only the few that fit what was asked, written short.

The whole toolbelt is about 300 schemas and 37,000 tokens, more than a small model's context and far more than it
chooses well from. So each local turn gets:

* the ``PICKS`` tools that best fit the user's words. BM25 over each tool's name, description and parameter names,
  plus cue words (the tool router's and ``_MORE_CUES``: "lamp" means the lights), the offline embedder
  (``memory/embeddings.py``) to order the matches, and a lift for tools used in the last few turns;
* the ``EVERYDAY`` tools, whatever was said ("it's too dark in here" shares no word with ``set_light``), then the
  next best matches, as many as the budget holds. A toolbelt that fits the budget whole is offered whole;
* a fixed ``CORE`` set the turn's rules lean on (a pending unlock is confirmed or cancelled; memory);
* ``search_tools``, which the model calls when none of those fits. What it finds can be called on the next step of
  the same turn (``with_found``);
* terse schemas (``terse``): a short description and bare parameters. Parameter names, types, enums and required
  fields are never changed, and a call is still checked against the tool's full schema when it runs.

All of it stays under ``TOKEN_BUDGET`` tokens of schema a turn. ``shortlist`` takes the active tools as its input
and only ever chooses among them, so a caller can narrow the list (by pack, offline) before it.

Only ``LocalEngine.turn`` shortlists. Claude's turns send an always-on set and defer the rest (``brain/tool_tiers.py``,
which reuses ``rank`` for its ``search_tools``). ``BASIL_TOOL_PRUNING=0`` turns this off: the local mind goes back to its short fixed toolbelt and the tool router (``brain/router.py``).
"""
from __future__ import annotations

import json
import math
import os
import re
from functools import lru_cache
from typing import Any, Iterable

from . import router

PICKS = 4             # best matches that go before the everyday tools
SHORTLIST_MAX = 20    # the most tools a turn is offered, besides the core set and search_tools
TOKEN_BUDGET = 1500   # schema tokens a turn, by local_engine.approx_tokens
# what people ask for every day, most common first: the budget drops the last ones first
EVERYDAY = ("set_light", "set_timer", "set_reminder", "set_thermostat", "spotify", "calendar_events", "set_switch",
            "shopping_list", "log_workout", "health_summary", "write_note", "run_protocol", "get_house_state")
CORE = ("confirm_action", "cancel_action", "remember", "recall")
SEARCH = "search_tools"
SEARCH_K = 4
DESC_CHARS = 110      # a terse description
TIGHT_DESC_CHARS = 70  # and the shorter one a full turn falls back to
PARAM_CHARS = 40      # a terse parameter note

K1, B = 1.2, 0.75     # BM25's usual constants
NAME_REPEAT = 3       # a word in the tool's name counts three times
EMBED_WEIGHT = 0.5
EMBED_FLOOR = 0.12    # the hashing embedder's noise: a cosine under this says nothing
CUE_WEIGHT = 1.0      # a cue word counts as much as the best word match
RECENT_WEIGHT = 0.35

# cue words for tools outside the router's short toolbelt: what people say -> the tools it points at
_MORE_CUES: dict[tuple[str, ...], tuple[str, ...]] = {
    # the house
    ("thermostat", "temperature", "heat", "heating", "cool", "cooling", "warmer", "colder", "cold", "hot", "chilly",
     "degrees", "ac"): ("set_thermostat",),
    ("lock", "unlock", "locked", "unlocked"): ("set_lock",),
    ("garage",): ("set_garage",),
    ("plug", "plugs", "switch", "outlet", "fan"): ("set_switch",),
    ("camera", "cameras", "porch", "driveway", "doorbell"): ("camera_events", "analyze_camera"),
    ("routine", "protocol", "goodnight", "leaving", "heading"): ("run_protocol",),
    ("shutoff", "breaker", "appliance", "warranty", "manual", "model", "dishwasher", "washer", "dryer", "fridge",
     "furnace", "heater"): ("house_manual", "house_facts"),
    ("filter", "gutters", "maintenance", "batteries"): ("home_maintenance",),
    # mail, money and papers
    ("inbox", "triage"): ("inbox_scan", "inbox_actions"),
    ("promise", "promised"): ("email_promises",),
    ("nudge", "quiet"): ("follow_up_drafts",),
    ("handled", "handle", "finished", "left"): ("handled_for_you",),
    ("bill", "bills", "utility", "utilities", "electric", "electricity", "water", "gas"): ("utility_bills",),
    ("subscription", "subscriptions", "renewal", "renewals", "recurring"): ("subscriptions",),
    ("tax", "taxes", "w2", "1099"): ("tax_documents",),
    ("file", "files", "folder", "document", "documents", "pdf"): ("search_files", "read_file", "list_files",
                                                                  "search_documents"),
    ("policy", "insurance", "warranty", "lease", "closing", "papers", "paperwork"): ("search_documents",),
    ("scan", "scanned", "photographed", "receipt"): ("scan_extract",),
    ("save", "write", "jot"): ("write_note", "append_to_file"),
    ("week", "weekly"): ("plan_my_week", "weekly_review"),
    ("deadline", "deadlines", "due"): ("key_dates", "key_date_add"),
    ("text", "texts", "texted", "message"): ("phone_text", "phone_texts"),
    ("call", "dial", "phone"): ("phone_call",),
    ("song", "music", "play", "pause", "playlist", "spotify", "volume"): ("spotify", "spotify_now"),
    # training and health
    ("bench", "squat", "squats", "deadlift", "deadlifts", "press", "curl", "curls", "rows", "reps", "sets", "set",
     "pullups", "pushups", "lifted"): ("log_set", "lift_history", "lift_next"),
    ("pr", "max", "heaviest", "best"): ("lift_history", "strength_targets"),
    ("ran", "jogged", "mile", "miles", "5k", "10k", "plank", "workout", "rowed", "biked", "swam"): ("log_workout",),
    ("plan", "program", "session", "exercise", "exercises", "swap", "cleared"): ("training_plan",),
    ("weigh", "weighed", "weight", "pounds", "lbs", "scale"): ("log_weight",),
    ("ate", "eat", "eaten", "breakfast", "lunch", "dinner", "snack", "calories", "protein", "meal",
     "food"): ("log_food",),
    ("habit", "habits"): ("habit_add",),
    ("pain", "sore", "hurts", "hurting", "ache", "aches", "neck", "shoulder"): ("pain_log", "pain_patterns"),
    ("sleep", "slept", "hrv", "heart", "resting", "months"): ("health_long_term",),
    ("stress", "stressed", "stresses", "stressful", "patterns", "pattern", "helps", "good", "better", "habits",
     "schedule", "affects", "triggers", "body", "battery", "sleep", "hrv"): ("health_patterns",),
    ("scratch", "oops"): ("undo_workout",),
}
CUES: dict[str, tuple[str, ...]] = dict(router.CUES)
for _said, _tools in _MORE_CUES.items():
    for _w in _said:
        CUES[_w] = tuple(dict.fromkeys(CUES.get(_w, ()) + _tools))

SEARCH_TOOL: dict[str, Any] = {"type": "function", "function": {
    "name": SEARCH,
    "description": "Find another tool when none of these fits. Say what you need in a few words; what it finds "
                   "can be called on your next step.",
    "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}}}


def enabled() -> bool:
    return os.environ.get("BASIL_TOOL_PRUNING", "1").strip().lower() not in ("0", "off", "false", "no")


def _fn(tool: dict[str, Any]) -> dict[str, Any]:
    return tool.get("function") or {}


def _name(tool: dict[str, Any]) -> str:
    return str(_fn(tool).get("name") or "")


def _stems(text: str) -> list[str]:
    return [router._stem(w) for w in router._words(text)]


def _param_names(schema: Any) -> list[str]:
    props = schema.get("properties") if isinstance(schema, dict) else None
    return list(props) if isinstance(props, dict) else []


# ------------------------------------------------------------------------------------------------ the index
class _Index:
    """BM25 statistics and embeddings for one list of tools (built once per list, see ``_index``)."""

    def __init__(self, docs: tuple[tuple[str, str, str], ...]) -> None:
        self.names = [d[0] for d in docs]
        self.tf: list[dict[str, int]] = []
        for name, description, params in docs:
            counts: dict[str, int] = {}
            for w in _stems(name.replace("_", " ")) * NAME_REPEAT + _stems(description) + _stems(params):
                counts[w] = counts.get(w, 0) + 1
            self.tf.append(counts)
        self.length = [sum(c.values()) for c in self.tf]
        self.avg = (sum(self.length) / len(self.length)) if self.length else 1.0
        df: dict[str, int] = {}
        for counts in self.tf:
            for w in counts:
                df[w] = df.get(w, 0) + 1
        n = len(docs)
        self.idf = {w: math.log(1 + (n - d + 0.5) / (d + 0.5)) for w, d in df.items()}
        self.embedder: Any = None
        self.vectors: list[Any] = []
        try:  # no numpy, or an embedder that can't load: BM25 alone
            from ..memory.embeddings import default_embedder

            self.embedder = default_embedder()
            self.vectors = [self.embedder.embed(f"{n_.replace('_', ' ')}. {d}") for n_, d, _ in docs]
        except Exception:  # noqa: BLE001
            self.embedder, self.vectors = None, []

    def bm25(self, asked: list[str]) -> list[float]:
        out = []
        for counts, length in zip(self.tf, self.length):
            score = 0.0
            for w in set(asked):
                f = counts.get(w, 0)
                if f:
                    score += self.idf[w] * f * (K1 + 1) / (f + K1 * (1 - B + B * length / self.avg))
            out.append(score)
        return out

    def cosines(self, text: str) -> list[float]:
        if self.embedder is None:
            return [0.0] * len(self.names)
        q = self.embedder.embed(text)
        return [float(q @ v) for v in self.vectors]  # both are unit length


@lru_cache(maxsize=8)
def _index(docs: tuple[tuple[str, str, str], ...]) -> _Index:
    return _Index(docs)


def rank(tools: list[dict[str, Any]], text: str, recent: Iterable[str] = ()) -> list[tuple[str, float]]:
    """Every tool in ``tools`` with its fit to ``text``, best first (ties keep the list's order)."""
    index = _index(tuple((_name(t), str(_fn(t).get("description") or ""),
                          " ".join(_param_names(_fn(t).get("parameters")))) for t in tools))
    words = router._words(text)
    bm = index.bm25([router._stem(w) for w in words])
    top = max(bm, default=0.0) or 1.0
    cos = index.cosines(text) if words else [0.0] * len(bm)
    recent = set(recent)
    scored = []
    for i, name in enumerate(index.names):
        score = bm[i] / top + CUE_WEIGHT * sum(1 for w in words if name in CUES.get(w, ()))
        # shortcut: the hashing embedder only re-orders tools a word or a cue already matched (alone it is noise:
        # "hmm" sits 0.32 from let_go). With a neural embedder installed, let a high cosine count on its own.
        if score > 0 and cos[i] >= EMBED_FLOOR:
            score += EMBED_WEIGHT * cos[i]
        if name in recent:
            score += RECENT_WEIGHT
        scored.append((name, score))
    order = sorted(range(len(scored)), key=lambda i: (-scored[i][1], i))
    return [scored[i] for i in order]


# ------------------------------------------------------------------------------------------------ terse schemas
def _short(text: str, limit: int) -> str:
    """Whole leading sentences of ``text`` that fit ``limit``; a first sentence longer than that is cut at a word."""
    text = " ".join(str(text or "").split())
    if len(text) <= limit:
        return text
    out = ""
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        nxt = f"{out} {sentence}".strip()
        if len(nxt) > limit:
            break
        out = nxt
    return out or text[:limit].rsplit(" ", 1)[0].rstrip(" ,;:(") + "…"


def _slim(schema: Any, notes: bool = True) -> Any:
    """The schema with only what a call needs: names, types, enums, required, and a short note per parameter."""
    if not isinstance(schema, dict):
        return schema
    out: dict[str, Any] = {}
    for key, value in schema.items():
        if key == "properties" and isinstance(value, dict):
            out[key] = {name: _slim(prop, notes) for name, prop in value.items()}
        elif key == "items":
            out[key] = _slim(value, notes)
        elif key == "description":
            if notes and "enum" not in schema and (note := _short(value, PARAM_CHARS)):
                out[key] = note
        elif key in ("type", "enum", "required", "anyOf", "oneOf"):
            if value or key != "required":
                out[key] = value
    return out


def terse(tool: dict[str, Any], tight: bool = False) -> dict[str, Any]:
    """``tool`` (OpenAI format) with a short description and bare parameters. Same name, same parameter names.
    ``tight`` is the shorter form a full turn falls back to: a briefer description, no parameter notes."""
    fn = _fn(tool)
    return {"type": "function", "function": {
        "name": fn.get("name"),
        "description": _short(fn.get("description") or "", TIGHT_DESC_CHARS if tight else DESC_CHARS),
        "parameters": _slim(fn.get("parameters"), notes=not tight) or {"type": "object", "properties": {}}}}


def tokens(tools: list[dict[str, Any]]) -> int:
    from .local_engine import approx_tokens  # local_engine imports this module

    return approx_tokens(tools)


# ------------------------------------------------------------------------------------------------ a turn's tools
def _fit(ranked: list[dict[str, Any]], fixed: list[dict[str, Any]], budget: int) -> list[dict[str, Any]]:
    """The picks (best first), the fixed tools, then ``search_tools``. Over ``budget``, every schema takes its
    tight form; still over, the weakest picks go."""
    ranked = list(ranked)
    if tokens([*ranked, *fixed, SEARCH_TOOL]) > budget:  # shorter words before fewer tools
        ranked, fixed = [terse(t, tight=True) for t in ranked], [terse(t, tight=True) for t in fixed]
    while ranked and tokens([*ranked, *fixed, SEARCH_TOOL]) > budget:
        ranked.pop()
    return [*ranked, *fixed, SEARCH_TOOL]


def shortlist(tools: list[dict[str, Any]], text: str, recent: Iterable[str] = (), core: Iterable[str] = CORE,
              budget: int = TOKEN_BUDGET) -> list[dict[str, Any]]:
    """This turn's tools, terse, chosen only from ``tools`` (the active ones, OpenAI format): the ``PICKS`` best fits
    to ``text``, the everyday tools and the next best fits while they fit the budget, then the core set, then
    ``search_tools``. The everyday tools lead in a fixed order, so most of the list reads the same from turn to turn
    and the model server's prompt cache is reused."""
    by = {_name(t): t for t in tools}
    core = [n for n in core if n in by]
    whole = len(by) - len(core) <= SHORTLIST_MAX
    ranked = [n for n, score in rank(tools, text, recent) if n not in core and (whole or score > 0)]
    everyday = [n for n in EVERYDAY if n in by and n not in core]
    keep = list(dict.fromkeys([*ranked[:PICKS], *everyday, *ranked]))[:SHORTLIST_MAX]
    out = _fit([terse(by[n]) for n in keep], [terse(by[n]) for n in core], budget)
    place = {n: i for i, n in enumerate(dict.fromkeys([*everyday, *(n for n in by if n not in core), *core, SEARCH]))}
    return sorted(out, key=lambda t: place[_name(t)])


def search(tools: list[dict[str, Any]], query: str, exclude: Iterable[str] = (),
           k: int = SEARCH_K) -> list[dict[str, Any]]:
    """Up to ``k`` more tools from ``tools`` that fit ``query``, terse, leaving out the ones already on offer."""
    by = {_name(t): t for t in tools}
    skip = set(exclude) | {SEARCH}
    return [terse(by[n]) for n, score in rank(tools, query) if score > 0 and n not in skip][:k]


def with_found(tools: list[dict[str, Any]], found: list[dict[str, Any]], core: Iterable[str] = CORE,
               budget: int = TOKEN_BUDGET) -> list[dict[str, Any]]:
    """The turn's list after a search: what it found first, then as many of the earlier picks as still fit."""
    core = set(core)
    fixed = [t for t in tools if _name(t) in core]
    earlier = [t for t in tools if _name(t) not in core and _name(t) != SEARCH]
    return _fit([*found, *earlier], fixed, budget)


def found_message(found: list[dict[str, Any]]) -> str:
    """What ``search_tools`` tells the model."""
    if not found:
        return json.dumps({"found": [], "note": "No tool fits that. Tell the user you can't do it."})
    return json.dumps({"found": [{"name": _name(t), "description": _fn(t).get("description")} for t in found],
                       "note": "You can call these now. Use the one that fits, or say you can't do that."})
