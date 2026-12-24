"""Permission policy with a "minimal" default: most home actions just happen. Standard library only.

Builds on safety.py (the action table) and guard.py (outside text). Every rule is a setting.

Default ("minimal"):
  act, no question:  timers, scenes, lights, plugs, thermostat, media, reminders (and reading)
  ask first:         sending messages or making calls; anything that spends or moves money;
                     any action proposed after this turn read email, web or file text (guard.py)
  refused:           locks, garage doors and gates, alarm, cameras (read-only)
  ask:               anything not in the table (scripts, unknown tools, odd names)

    from policy import decide, load_settings
    s = load_settings("policy.json")            # or DEFAULTS
    d = decide({"name": "climate.set_temperature", "args": {"entity_id": "climate.hall"}}, turn=None, settings=s)
    d.verdict   # "act", "ask" or "refuse"

Switching a setting off moves its row one step: an act row then asks, an ask row then acts, a block then asks
(a lock is never changed without a question, whatever the settings). Every action that names several
devices is judged by the strictest one. A scene acts unless its name sounds like a door, lock, alarm or
camera, or the app passes the scene's devices and one of them is blocked.
"""
import json
import os
import re
from collections import namedtuple

try:
    from . import safety
except ImportError:  # run as a script from this folder
    import safety

Decision = namedtuple("Decision", "verdict cls say targets decision_id")

ACT_ROWS = ("timer", "scene", "light", "plug", "climate", "media", "reminder")
DEFAULTS = {
    "profile": "minimal",
    "act_without_asking": {k: True for k in ACT_ROWS},
    "confirm_messages_and_calls": True,
    "confirm_money": True,
    "confirm_after_reading_outside_text": True,
    "block_locks": True,
    "block_garage": True,
    "block_alarm": True,
    "block_cameras": True,
}
BLOCK_KEY = {"lock": "block_locks", "garage": "block_garage", "alarm": "block_alarm", "camera": "block_cameras"}
EXTRA_DOMAIN = {"climate": "climate", "scene": "scene", "timer": "timer", "todo": "reminder", "reminder": "reminder"}
EXTRA_TOOL = {"timer_start": "timer", "scene_activate": "scene", "scene_on": "scene", "thermostat_set": "climate",
              "climate_set": "climate", "reminder_set": "reminder", "reminder_add": "reminder", "todo_add": "reminder"}
ORDER = {"act": 0, "ask": 1, "refuse": 2}
SAY = dict(safety.SAY)
SAY.update({
    "scene_risky": "That scene's name sounds like it controls a door, lock, alarm or camera. Should I go ahead?",
    "asks_by_setting": "Your settings say to ask first for this. Should I go ahead?",
    "block_off": "Your settings allow this, but it changes a lock, garage door, alarm or camera. Should I go ahead?",
})


def load_settings(path):
    """Read settings from a JSON file. A missing file gives the defaults. A bad file is left untouched and the
    defaults are used, with a plain error to show. Returns (settings, error or None)."""
    if not os.path.exists(path):
        return merged({}), None
    try:
        with open(path, encoding="utf-8") as f:
            raw = json.load(f)
        if not isinstance(raw, dict):
            raise ValueError("not a settings object")
    except (OSError, ValueError) as e:
        return merged({}), "The permission settings file couldn't be read (%s), so the defaults are on." % (
            type(e).__name__)
    return merged(raw), None


def merged(raw):
    """Defaults with the user's choices on top. Only true/false values are taken; anything else keeps the default."""
    s = json.loads(json.dumps(DEFAULTS))
    acts = raw.get("act_without_asking") if isinstance(raw.get("act_without_asking"), dict) else {}
    for k in ACT_ROWS:
        if isinstance(acts.get(k), bool):
            s["act_without_asking"][k] = acts[k]
    for k in DEFAULTS:
        if k not in ("profile", "act_without_asking") and isinstance(raw.get(k), bool):
            s[k] = raw[k]
    return s


def warnings(settings):
    """Plain sentences for the Settings screen about choices that remove a question."""
    out = []
    if not settings["confirm_after_reading_outside_text"]:
        out.append("Text in an email, web page or file could make me do things without asking you first.")
    if not settings["confirm_money"]:
        out.append("I could buy things or move money without asking you first.")
    if not settings["confirm_messages_and_calls"]:
        out.append("I could send messages or place calls in your name without asking you first.")
    off = [k.split("_", 1)[1] for k, v in settings.items() if k.startswith("block_") and v is False]
    if off:
        out.append("I'll ask before changing %s instead of refusing." % ", ".join(off))
    return out


def _cls_entity(ent, service):
    if ent and "." in ent and ent.split(".", 1)[0] in EXTRA_DOMAIN:
        dom, obj = ent.split(".", 1)
        cls = EXTRA_DOMAIN[dom]
        if cls == "scene" and safety.RISKY_NAME.search(obj):
            return "scene_risky"
        return cls
    return safety._entity_class(ent, service)


def classify(action, scene_members=None):
    """(class, targets). Adds climate, scene, timer and reminder rows to safety.py's table."""
    if not isinstance(action, dict):
        return "unknown", []
    name = safety._norm(action.get("name", ""))
    args = action.get("args") if isinstance(action.get("args"), dict) else {}
    if name in ("call_service", "ha_call_service", "homeassistant.call_service"):
        dom, svc = safety._norm(args.get("domain", "")), safety._norm(args.get("service", ""))
        name = dom + "." + svc if dom and svc else None
    if name is None:
        return "unknown", []
    ents = safety._entities(args)
    service = name.split(".", 1)[1] if "." in name else name
    classes = None
    if name in EXTRA_TOOL:
        classes = [EXTRA_TOOL[name]]
        target = safety._norm(args.get("scene", args.get("name", ""))) or ""
        if classes[0] == "scene" and safety.RISKY_NAME.search(target):
            classes = ["scene_risky"]
        classes += [_cls_entity(e, service) for e in ents]
    elif "." in name and name.split(".", 1)[0] in EXTRA_DOMAIN and service not in safety.READ_SERVICES:
        dom = name.split(".", 1)[0]
        classes = [EXTRA_DOMAIN[dom]] + [_cls_entity(e, service) for e in ents]
    elif name.startswith("homeassistant.") and ents and service not in safety.READ_SERVICES:
        classes = [_cls_entity(e, service) for e in ents]
    if classes is None:
        cls, targets = safety.classify(action)
        classes, ents = [cls], targets
    if any(c in ("scene", "scene_risky") for c in classes) and scene_members:
        classes += [_cls_entity(safety._norm(m), "turn_on") for m in scene_members]
    return classes, ents


def verdict(cls, settings):
    if cls == "read":
        return "act"
    if cls in ACT_ROWS:
        return "act" if settings["act_without_asking"][cls] else "ask"
    if cls in ("plug_risky", "scene_risky", "unknown"):
        return "ask"
    if cls in BLOCK_KEY:
        return "refuse" if settings[BLOCK_KEY[cls]] else "ask"
    if cls in ("message", "call"):
        return "ask" if settings["confirm_messages_and_calls"] else "act"
    if cls in ("purchase", "money"):
        return "ask" if settings["confirm_money"] else "act"
    return "ask"


def _say(cls, v, settings):
    if v == "act":
        return None
    if cls in BLOCK_KEY and v == "ask":
        return SAY["block_off"]
    if cls in ACT_ROWS:
        return SAY["asks_by_setting"]
    return SAY.get(cls, SAY["unknown"])


def check(action, settings=None, scene_members=None):
    settings = settings or merged({})
    classes, targets = classify(action, scene_members)
    if isinstance(classes, str):
        classes = [classes]
    worst = max(classes, key=lambda c: (ORDER[verdict(c, settings)], c)) if classes else "unknown"
    v = verdict(worst, settings)
    shown = {"plug_risky": "plug", "scene_risky": "scene"}.get(worst, worst)
    return Decision(v, shown, _say(worst, v, settings), targets, None)


def decide(action, turn=None, settings=None, scene_members=None):
    """check() plus the outside-text guard (when its setting is on). The stricter answer wins."""
    settings = settings or merged({})
    d = check(action, settings, scene_members)
    if turn is None or d.verdict == "refuse":
        return d
    name = action.get("name") if isinstance(action, dict) else None
    if turn.allowed is not None and d.cls != "read" and name not in turn.allowed:
        return Decision("refuse", d.cls, "That wasn't offered for this task, so I won't do it.", d.targets, None)
    if d.cls == "read" or not turn.tainted or not settings["confirm_after_reading_outside_text"]:
        return d
    saved = turn.allowed
    turn.allowed = None
    try:
        g = turn.check({"name": name if isinstance(name, str) else "?",
                        "args": action.get("args") if isinstance(action.get("args"), dict) else {}})
    finally:
        turn.allowed = saved
    return Decision("ask", d.cls, g.question, d.targets, g.id)


def table_markdown(settings=None):
    settings = settings or merged({})
    rows = ["| what | now |", "|---|---|"]
    for cls in ("read",) + ACT_ROWS + ("message", "call", "purchase", "money", "lock", "garage", "alarm",
                                          "camera", "unknown"):
        rows.append("| %s | %s |" % (cls, verdict(cls, settings)))
    rows.append("| after reading email, web or file text | %s |" % (
        "ask" if settings["confirm_after_reading_outside_text"] else "same as the row above"))
    return "\n".join(rows)


if __name__ == "__main__":
    import sys
    s, err = load_settings(sys.argv[1]) if len(sys.argv) > 1 else (merged({}), None)
    if err:
        print(err)
    print(table_markdown(s))
    for w in warnings(s):
        print("Note:", w)
