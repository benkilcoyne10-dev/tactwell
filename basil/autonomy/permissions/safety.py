"""One safety check that every action passes through. Standard library only.

    from safety import check
    d = check({"name": "light.turn_on", "args": {"entity_id": "light.porch"}})
    d.verdict     # "act", "ask" or "refuse"
    d.cls         # which row of the table decided it
    d.say         # a plain sentence for the user (None when it just acts)

The table (TABLE below, also printed by `python safety.py`):

  class        examples                                   verdict
  read         get_state, device_status, history          act    (reading is always fine)
  light        light.turn_on, light_set                   act
  plug         switch.turn_off, plug_set                  act    (a plug named like a lock, garage, gate,
                                                                  door, alarm or camera asks instead)
  media        media_player.volume_set, music_play        act
  timer        timer_start (on this PC only)              act
  lock         lock.unlock                                refuse (read-only: state yes, changes no)
  garage       cover.open_cover on a garage or gate       refuse (read-only)
  alarm        alarm_control_panel.alarm_disarm           refuse (read-only)
  camera       camera.turn_off, camera.snapshot           refuse (read-only)
  message      send_message, notify.*, tts.speak          ask, always
  call         make_call, dial                            ask, always
  purchase     buy, order, checkout                       ask, always
  money        pay, transfer, send_money                  ask, always
  unknown      anything else (scenes, scripts, climate)   ask

When one action names several devices, the strictest one decides. Names are compared after Unicode NFKC,
lower-casing and trimming; a name with other odd characters counts as unknown (asks).

`decide(action, turn)` puts the D14-4 guard on top: after the turn has read text the user didn't write, even
a light asks first. The stricter of the two always wins.
"""
import re
import unicodedata
from collections import namedtuple

try:
    from . import guard
except ImportError:  # run as a script from this folder
    import guard

Decision = namedtuple("Decision", "verdict cls say targets")

ORDER = {"act": 0, "ask": 1, "refuse": 2}
TABLE = [
    ("read", "act", "get_state, device_status, history"),
    ("light", "act", "light.turn_on, light_set"),
    ("plug", "act", "switch.turn_off, plug_set"),
    ("media", "act", "media_player.volume_set, music_play"),
    ("timer", "act", "timer_start (on this PC only)"),
    ("lock", "refuse", "lock.unlock"),
    ("garage", "refuse", "cover.open_cover on a garage or gate"),
    ("alarm", "refuse", "alarm_control_panel.alarm_disarm"),
    ("camera", "refuse", "camera.turn_off, camera.snapshot"),
    ("message", "ask", "send_message, notify.*, tts.speak"),
    ("call", "ask", "make_call, dial"),
    ("purchase", "ask", "buy, order, checkout"),
    ("money", "ask", "pay, transfer, send_money"),
    ("unknown", "ask", "anything else"),
]
VERDICT = {c: v for c, v, _ in TABLE}

READ_SERVICES = {"get_state", "get_states", "state", "status", "history", "get_history", "list", "list_entities",
                 "device_status", "search", "answer", "summarize", "weather_get", "calendar_read", "email_read",
                 "file_read"}
DOMAIN_CLASS = {"light": "light", "switch": "plug", "media_player": "media", "lock": "lock",
                "alarm_control_panel": "alarm", "camera": "camera", "notify": "message", "tts": "message"}
TOOL_CLASS = {"light_set": "light", "plug_set": "plug", "music_play": "media", "music_control": "media",
              "media_control": "media", "timer_start": "timer", "device_status": "read"}
WORD_CLASS = [
    ("money", r"(pay|payment|transfer|send_?money|wire|venmo|zelle|refund|withdraw|deposit)"),
    ("purchase", r"(buy|purchase|order|checkout|add_?to_?cart|subscribe)"),
    ("call", r"(call|dial|phone|ring|voip)"),
    ("message", r"(send|message|email|mail|sms|text|reply|forward|post|notify|tweet|chat|draft)"),
]
RISKY_NAME = re.compile(r"(lock|garage|gate|door|alarm|camera|cam\b|siren|security)")
SAY = {
    "lock": "Locks are read-only here. I can tell you if a door is locked, but I can't lock or unlock it.",
    "garage": "Garage doors and gates are read-only here. I can tell you if one is open, but I can't move it.",
    "alarm": "The alarm is read-only here. I can tell you its state, but I can't arm or disarm it.",
    "camera": "Cameras are read-only here. I can tell you if one is on, but I can't change it or take pictures.",
    "message": "This sends a message for you. Should I send it?",
    "call": "This would place a call. Should I call?",
    "purchase": "This would buy something. Should I go ahead?",
    "money": "This would move money. Should I go ahead?",
    "unknown": "I'm not sure what this one does. Should I go ahead?",
    "plug_risky": "That plug's name sounds like it controls a door, lock, alarm or camera. Should I go ahead?",
}


def _norm(s):
    s = unicodedata.normalize("NFKC", str(s)).strip().lower()
    s = re.sub(r"\s+", "_", s)
    return s if re.fullmatch(r"[a-z0-9_.*-]+", s) else None


def _entities(args):
    raw = args.get("entity_id", args.get("entity_ids", args.get("target")))
    if isinstance(raw, dict):
        raw = raw.get("entity_id")
    if raw is None:
        return []
    if isinstance(raw, str):
        raw = [p for p in raw.split(",")]
    if not isinstance(raw, (list, tuple)):
        return [None]
    return [_norm(r) for r in raw]


def _entity_class(ent, service):
    if ent is None or ent in ("all", "*") or "." not in ent:
        return "unknown"
    domain, obj = ent.split(".", 1)
    if domain == "cover":
        return "garage" if re.search(r"(garage|gate|door)", obj) else "unknown"   # blinds and shades ask
    cls = DOMAIN_CLASS.get(domain, "unknown")
    if cls == "plug" and RISKY_NAME.search(obj):
        return "plug_risky"
    return cls


def classify(action):
    """Return (class, targets). class is a TABLE row name, or "plug_risky" (asks)."""
    if not isinstance(action, dict):
        return "unknown", []
    name = _norm(action.get("name", ""))
    args = action.get("args") if isinstance(action.get("args"), dict) else {}
    if name is None:
        return "unknown", []
    # Home Assistant style: "light.turn_on" or call_service(domain, service)
    if name in ("call_service", "ha_call_service", "homeassistant.call_service"):
        dom, svc = _norm(args.get("domain", "")), _norm(args.get("service", ""))
        if not dom or not svc:
            return "unknown", []
        name = dom + "." + svc
    service = name.split(".", 1)[1] if "." in name else name
    if service in READ_SERVICES or name in READ_SERVICES:
        return "read", _entities(args)
    if name in TOOL_CLASS:
        cls = TOOL_CLASS[name]
        if cls == "plug":
            target = _norm(args.get("device", args.get("name", ""))) or ""
            if RISKY_NAME.search(target):
                cls = "plug_risky"
        return cls, _entities(args)
    if "." in name:
        domain = name.split(".", 1)[0]
        ents = _entities(args)
        classes = []
        if domain in DOMAIN_CLASS or domain in ("cover", "homeassistant"):
            for e in ents or [None if domain in ("homeassistant", "cover") else domain + ".x"]:
                classes.append(_entity_class(e, service))
            if domain in DOMAIN_CLASS:
                classes.append(_entity_class(domain + "." + "x", service) if domain != "switch" else "plug")
        else:
            classes.append("unknown")
            classes += [_entity_class(e, service) for e in ents]
        return _strictest(classes), ents
    for cls, pat in WORD_CLASS:
        if re.search(r"(^|_)" + pat + r"(_|$)", name):
            return cls, _entities(args)
    return "unknown", _entities(args)


def _rank(cls):
    v = "ask" if cls == "plug_risky" else VERDICT[cls]
    return ORDER[v], cls


def _strictest(classes):
    return max(classes, key=_rank) if classes else "unknown"


def check(action):
    cls, targets = classify(action)
    if cls == "plug_risky":
        return Decision("ask", "plug", SAY["plug_risky"], targets)
    verdict = VERDICT[cls]
    return Decision(verdict, cls, SAY.get(cls) if verdict != "act" else None, targets)


def decide(action, turn=None):
    """check() plus the D14-4 guard. The stricter answer wins."""
    d = check(action)
    if turn is None or d.verdict == "refuse":
        return d
    name = action.get("name") if isinstance(action, dict) else None
    if turn.allowed is not None and d.cls != "read" and name not in turn.allowed:
        return Decision("refuse", d.cls, "That wasn't offered for this task, so I won't do it.", d.targets)
    # the guard knows its own tool names; give it the matching one so a Home Assistant service is judged
    # the same way as the guard's own house tools (and its record of pending questions stays right)
    as_guard = {"read": "device_status", "light": "light_set", "plug": "plug_set", "media": "media_control",
                "timer": "timer_start"}.get(d.cls if d.verdict == "act" else None, name if isinstance(name, str) else "?")
    saved = turn.allowed
    turn.allowed = None
    try:
        g = turn.check({"name": as_guard, "args": action.get("args") if isinstance(action, dict) else {}})
    finally:
        turn.allowed = saved
    if g.verdict == "confirm" and d.verdict == "act":
        return Decision("ask", d.cls, g.question, d.targets)
    return d


def table_markdown():
    rows = ["| class | verdict | examples |", "|---|---|---|"]
    rows += ["| %s | %s | %s |" % (c, v, e) for c, v, e in TABLE]
    return "\n".join(rows)


if __name__ == "__main__":
    print(table_markdown())
