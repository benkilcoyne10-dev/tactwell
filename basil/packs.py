"""First-run packs: pick what you want (Home by voice, Life admin, Fitness); each one switches its features on.

The owner picks any of the three at first run and can change the pick later in Settings. ``PACKS`` is the one
place that says what belongs to each pack: its pages (``tabs``), its off-by-default feature switches (``flags``)
and its tools (``tool_categories`` plus ``tools``). A tool in no pack is always on. Saving a pick applies at once,
with no restart: the tools the model is offered (``ToolRegistry.active()``), the pages on screen and the switches
all follow it. Until a pick is saved nothing is hidden and every tool is offered, so an install that never saw the
picker works the way it always did. The pick is one settings row (``packs.chosen``).

The picker itself shows on Today only when ``BASIL_FIRST_RUN_GUIDE=on`` (the same switch as the first-run guide)
and no pick has been saved yet. Nothing here reaches the network.
"""
from __future__ import annotations

import importlib.util
import json
import os
from collections.abc import Callable, MutableMapping
from typing import Any

ENV = "BASIL_FIRST_RUN_GUIDE"
KEY = "packs.chosen"
ON = ("1", "on", "true", "yes")

# flags: the off-by-default features the pack switches on. tabs: the pages that belong to it (hidden without it).
# tool_categories and tools: the tools that belong to it (not offered to the model without it).
PACKS: dict[str, dict[str, Any]] = {
    "home_voice": {
        "title": "Home by voice",
        "blurb": "Lights, locks and the thermostat by voice, with house rules in plain words.",
        "includes": ["House rules in plain words, tried out before they switch on",
                     "Separate sign-ins for others at home",
                     "The phone keeps working without a connection"],
        "flags": ("BASIL_AUTOMATIONS", "BASIL_HOUSEHOLD", "BASIL_OFFLINE_PHONE"),
        "tabs": ("Home",),
        "tool_categories": ("house",),
        "tools": ("house_status",),
    },
    "life_admin": {
        "title": "Life admin",
        "blurb": "Paperwork, mail and what's owed, kept in order.",
        "includes": ["Documents in: dates, amounts, who it's from, a suggested task",
                     "A business desk: quotes, invoices and what's owed, as drafts only",
                     "Search everything on this PC in one place",
                     "Bill checker: a medical bill beside the insurer's paper, and a letter to copy"],
        "flags": ("BASIL_DOCS_IN", "BASIL_BUSINESS_DESK", "BASIL_SEARCH", "BASIL_BILL_CHECK"),
        "tabs": ("Tasks",),
        "tool_categories": ("tasks",),
        "tools": ("email_summary", "utility_bills", "subscriptions", "tax_documents", "tax_document_expect",
                  "business_expenses", "packages", "package_dismiss", "move_in_utilities", "scan_extract",
                  "search_documents", "awaiting_replies", "email_promises", "follow_up_drafts", "draft_factory",
                  "business_compliance", "business_compliance_set", "unopened_newsletters"),
        # Mail and a calendar without Google belong here too. The owner sets this one by hand: switching it on
        # would replace a working Google sign-in, and it is read before the pick is loaded.
        "set_by_hand": ("GOOGLE_PROVIDER=open",),
    },
    "fitness": {
        "title": "Fitness",
        "blurb": "Training plans, and workouts logged by voice with records, progress and a rest timer.",
        "includes": ["\"Bench 185 for 3 sets of 5\" is a logged workout",
                     "A training plan by week that follows what you lift",
                     "Records and progress over time",
                     "Matched with a watch when one is connected"],
        "flags": ("BASIL_TRAINING_LOG",),
        "tabs": ("Health",),
        "tool_categories": ("health", "gym"),
        "tools": ("strength_targets",),
    },
}

# In a pack's category, but every install needs them: saying yes or no to a pending action, undo, the speakers,
# and the three everyday task tools.
ALWAYS_ON = frozenset({"confirm_action", "cancel_action", "list_pending_actions", "undo_last", "last_undoable",
                       "speak", "speaker_room", "add_task", "list_tasks", "update_task"})

# Each switch: its name on screen, and the module that reads it once at start-up. A build without that module has
# no such feature: the switch changes nothing there, so no restart is asked for. "" is a feature that reads its
# switch on every request (Documents in, Workouts by voice): it follows a pick at once and never asks for a restart.
FEATURES: dict[str, tuple[str, str]] = {
    "BASIL_AUTOMATIONS": ("House rules", "basil.automations"),
    "BASIL_HOUSEHOLD": ("Sign-ins for others at home", "basil.household"),
    "BASIL_OFFLINE_PHONE": ("The phone without a connection", "basil.offline_phone"),
    "BASIL_DOCS_IN": ("Documents in", ""),  # basil/cos/docsin.py, read each request
    "BASIL_BUSINESS_DESK": ("Business desk", "basil.bizdesk"),
    "BASIL_SEARCH": ("Search everything", "basil.search"),
    "BASIL_BILL_CHECK": ("Bill checker", ""),  # basil/cos/billcheck.py, read each request
    "BASIL_TRAINING_LOG": ("Workouts by voice", ""),  # basil/integrations/voicelog.py, read each request
}

# the switch behind each "includes" line: a line whose feature isn't in this build isn't shown on the picker
INCLUDE_FLAG: dict[str, str] = {
    "House rules in plain words, tried out before they switch on": "BASIL_AUTOMATIONS",
    "Separate sign-ins for others at home": "BASIL_HOUSEHOLD",
    "The phone keeps working without a connection": "BASIL_OFFLINE_PHONE",
    "Documents in: dates, amounts, who it's from, a suggested task": "BASIL_DOCS_IN",
    "A business desk: quotes, invoices and what's owed, as drafts only": "BASIL_BUSINESS_DESK",
    "Search everything on this PC in one place": "BASIL_SEARCH",
    "\"Bench 185 for 3 sets of 5\" is a logged workout": "BASIL_TRAINING_LOG",
}

_switched: set[str] = set()  # flags this module switched on: the only ones it ever switches back off
_at_start: frozenset[str] | None = None  # what the first apply_env switched on (features are wired at start-up)


def guide_enabled(env: Any = None) -> bool:
    return (os.environ if env is None else env).get(ENV, "").strip().lower() in ON


def chosen(db: Any) -> list[str] | None:
    """The saved pick, in PACKS order; None when the owner has never picked (nothing is hidden then)."""
    try:
        ids = json.loads(db.get_setting(KEY, "") or "null")
    except ValueError:
        return None
    return [p for p in PACKS if p in ids] if isinstance(ids, list) else None


def choose(db: Any, ids: Any) -> list[str]:
    """Save the pick (any of the three, or none). Raises ValueError for anything that isn't a list of pack ids."""
    if not isinstance(ids, list) or any(not isinstance(i, str) or i not in PACKS for i in ids):
        raise ValueError(f"packs is a list of: {', '.join(PACKS)}")
    picked = [p for p in PACKS if p in ids]
    db.set_setting(KEY, json.dumps(picked))
    return picked


def flags_for(picked: list[str] | None) -> set[str]:
    return {f for p in picked or () for f in PACKS[p]["flags"]}


def hidden_tabs(picked: list[str] | None) -> list[str]:
    """Pages that belong only to packs that weren't chosen. Nothing is hidden before a pick is saved."""
    if picked is None:
        return []
    shown = {t for p in picked for t in PACKS[p]["tabs"]}
    return [t for p in PACKS for t in PACKS[p]["tabs"] if t not in shown]


def pack_of(tool: Any) -> str | None:
    """The pack a tool belongs to. None: it belongs to no pack and is always on."""
    if tool.name in ALWAYS_ON:
        return None
    return next((pid for pid, p in PACKS.items()
                 if tool.name in p["tools"] or tool.category in p["tool_categories"]), None)


def offer(picked: list[str] | None) -> Callable[[Any], bool] | None:
    """The test ``ToolRegistry.active()`` applies for this pick: a tool of a pack that wasn't chosen is left out.
    None before a pick is saved: every tool is offered."""
    if picked is None:
        return None
    return lambda tool: pack_of(tool) in (None, *picked)


def wired_at_start(flag: str) -> bool:
    """Does this build have the feature behind the switch? It is wired in once, when the app starts."""
    try:
        return importlib.util.find_spec(FEATURES[flag][1]) is not None
    except (ImportError, ValueError):
        return False


def in_build(flag: str) -> bool:
    """Is the feature behind this switch in this build? One read on every request always is."""
    return FEATURES[flag][1] == "" or wired_at_start(flag)


def includes(pack_id: str) -> list[str]:
    """What the picker says a pack brings, leaving out what this build doesn't have."""
    return [line for line in PACKS[pack_id]["includes"]
            if line not in INCLUDE_FLAG or in_build(INCLUDE_FLAG[line])]


def needs_restart() -> list[str]:
    """Features switched on or off since start-up that only a restart can finish, by their names on screen."""
    changed = set() if _at_start is None else _switched ^ _at_start
    return [FEATURES[f][0] for f in FEATURES if f in changed and wired_at_start(f)]


def apply(basil: Any, picked: list[str] | None) -> None:
    """Make the pick take effect now: the switches, and the tools the model is offered from the next turn on."""
    apply_env(picked)
    basil.registry.offer = offer(picked)


def apply_env(picked: list[str] | None, env: MutableMapping[str, str] | None = None) -> set[str]:
    """Switch the chosen packs' features on in ``env`` and take back the ones this module switched on for a pack
    that's no longer chosen. A switch the owner set themselves (on or off, in .env) is never touched."""
    global _at_start
    env = os.environ if env is None else env
    want = flags_for(picked)
    for flag in _switched - want:
        env.pop(flag, None)
        _switched.discard(flag)
    for flag in want:
        if flag in _switched or not env.get(flag, "").strip():
            env[flag] = "on"
            _switched.add(flag)
    if _at_start is None:
        _at_start = frozenset(_switched)
    return set(_switched)


def status(db: Any, env: Any = None) -> dict[str, Any]:
    picked = chosen(db)
    return {
        "picked": picked is not None,
        "show_picker": guide_enabled(env) and picked is None,
        "packs": [{"id": pid, "title": p["title"], "blurb": p["blurb"], "includes": includes(pid),
                   "on": pid in (picked or ())} for pid, p in PACKS.items()],
        "hidden_tabs": hidden_tabs(picked),
        # pages and tools switch at once; only a feature this build wires in at start-up is named here
        "restart": needs_restart(),
    }
