"""One automation rule: what starts it, what must be true, what it does. Checked here, and read back in plain words.

Every rule, whether the plain parser or a model wrote it, passes ``validate``. Locks, the garage, the alarm and
cameras are never changed by a rule (``Refused``), here and again when it runs. A message or anything with money is
an *ask*: the rule puts the question in front of the user and sends or pays nothing. ``readable`` is the sentence
the user approves before a rule can be switched on.
"""
from __future__ import annotations

import re
from typing import Any, Mapping

DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
WEEKDAYS, WEEKEND, EVERY_DAY = [0, 1, 2, 3, 4], [5, 6], [0, 1, 2, 3, 4, 5, 6]

TRIGGERS = ("time", "sun", "device", "presence", "calendar", "mail")
CONDITIONS = ("dark", "light", "between", "days", "presence", "device")
ACTIONS = ("light", "thermostat", "house_mode", "say", "notify", "mail_summary", "next_event", "wait", "ask")
DEVICE_STATES = {"light": ("on", "off"), "motion": ("on", "off"), "door": ("locked", "unlocked"),
                 "garage": ("open", "closed"), "thermostat": ("heat", "cool", "auto", "off"),
                 "house_mode": ("home", "away", "night"),
                 # "door" above is a lock. These three are only ever read: a door's open sensor, a plug, this PC in use
                 "contact": ("open", "closed"), "plug": ("on", "off"), "pc": ("active", "idle")}
NEVER = re.compile(r"\b(lock|locks|unlock|unlocks|deadbolt|garage|alarm|arm|disarm|security system|camera|cameras|"
                   r"record|recording|siren)\b", re.I)
NEVER_WORDS = ("Rules never change locks, the garage, the alarm or cameras. Those stay yours to do. "
               "A rule can tell you about them instead: end it with \"notify me\".")
MAX_CONDITIONS, MAX_ACTIONS = 6, 6
MAX_TEXT = 300


class Refused(ValueError):
    """The rule asks for something no rule may do. The message says what, in plain words."""


def _hm(value: Any, what: str) -> str:
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", str(value or "").strip())
    if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
        raise ValueError(f"{what} is a time like 07:30")
    return f"{int(m.group(1)):02d}:{m.group(2)}"


def _days(value: Any) -> list[int]:
    if value in (None, "", []):
        return list(EVERY_DAY)
    if not isinstance(value, list) or not all(isinstance(d, int) and not isinstance(d, bool) and 0 <= d <= 6
                                              for d in value):
        raise ValueError("days are numbers 0 (Monday) to 6 (Sunday)")
    return sorted(set(value))


def _int(value: Any, lo: int, hi: int, what: str, default: int = 0) -> int:
    if value in (None, ""):
        return default
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != int(value) or not lo <= value <= hi:
        raise ValueError(f"{what} is a whole number from {lo} to {hi}")
    return int(value)


def _text(value: Any, what: str, limit: int = MAX_TEXT, required: bool = True) -> str:
    text = " ".join(str(value or "").split())
    if required and not text:
        raise ValueError(f"{what} is missing")
    if len(text) > limit:
        raise ValueError(f"{what} is longer than {limit} characters")
    return text


def _key(value: Any, what: str) -> str:
    key = re.sub(r"[^a-z0-9_]", "", str(value or "").strip().lower().replace(" ", "_").replace("-", "_"))[:40]
    if not key:
        raise ValueError(f"{what} is missing")
    return key


def _kind(obj: Any, allowed: tuple[str, ...], what: str) -> tuple[dict[str, Any], str]:
    if not isinstance(obj, Mapping):
        raise ValueError(f"each {what} is an object with a type")
    kind = str(obj.get("type") or "")
    if kind not in allowed:
        raise ValueError(f"a {what} type is one of {', '.join(allowed)}")
    return dict(obj), kind


def _device(obj: Mapping[str, Any], field: str) -> dict[str, Any]:
    kind = str(obj.get("kind") or "")
    if kind not in DEVICE_STATES:
        raise ValueError(f"a device kind is one of {', '.join(DEVICE_STATES)}")
    state = str(obj.get(field) or "")
    if state not in DEVICE_STATES[kind]:
        raise ValueError(f"a {kind} is {' or '.join(DEVICE_STATES[kind])}")
    ident = "garage" if kind == "garage" else "thermostat" if kind == "thermostat" else "house" \
        if kind == "house_mode" else "pc" if kind == "pc" else _key(obj.get("id"), f"which {kind}")
    return {"kind": kind, "id": ident, field: state}


def check_trigger(obj: Any) -> dict[str, Any]:
    t, kind = _kind(obj, TRIGGERS, "trigger")
    if kind == "time":
        return {"type": kind, "at": _hm(t.get("at"), "the time"), "days": _days(t.get("days"))}
    if kind == "sun":
        event = str(t.get("event") or "")
        if event not in ("sunrise", "sunset"):
            raise ValueError("a sun trigger is sunrise or sunset")
        return {"type": kind, "event": event, "offset_min": _int(t.get("offset_min"), -180, 180, "the offset"),
                "days": _days(t.get("days"))}
    if kind == "device":
        return {"type": kind, **_device(t, "to")}
    if kind == "presence":
        to = str(t.get("to") or "")
        if to not in ("home", "away"):
            raise ValueError("a presence trigger is home or away")
        return {"type": kind, "to": to}
    if kind == "calendar":
        when = str(t.get("when") or "start")
        if when not in ("start", "end"):
            raise ValueError("a calendar trigger is at an event's start or end")
        return {"type": kind, "when": when, "offset_min": _int(t.get("offset_min"), -240, 240, "the offset"),
                "match": _text(t.get("match"), "the event words", 80, required=False)}
    return {"type": kind, "from": _text(t.get("from"), "who it's from", 80, required=False),
            "about": _text(t.get("about"), "what it's about", 80, required=False)}


def check_condition(obj: Any) -> dict[str, Any]:
    c, kind = _kind(obj, CONDITIONS, "condition")
    if kind in ("dark", "light"):
        return {"type": kind}
    if kind == "between":
        start, end = _hm(c.get("start"), "the start"), _hm(c.get("end"), "the end")
        if start == end:
            raise ValueError("between needs two different times")
        return {"type": kind, "start": start, "end": end}
    if kind == "days":
        return {"type": kind, "days": _days(c.get("days"))}
    if kind == "presence":
        state = str(c.get("is") or "")
        if state not in ("home", "away"):
            raise ValueError("a presence condition is home or away")
        return {"type": kind, "is": state}
    return {"type": kind, **_device(c, "is")}


def check_action(obj: Any) -> dict[str, Any]:
    if isinstance(obj, Mapping) and obj.get("type") in ("lock", "unlock", "garage", "alarm", "camera", "door"):
        raise Refused(NEVER_WORDS)
    a, kind = _kind(obj, ACTIONS, "action")
    if kind == "light":
        room = _key(a.get("room"), "which light")  # a light only: set_light can't open or unlock anything
        on = a.get("on")
        if not isinstance(on, bool):
            raise ValueError("a light action says on (true) or off (false)")
        out: dict[str, Any] = {"type": kind, "room": room, "on": on}
        if on and a.get("brightness") not in (None, ""):
            out["brightness"] = _int(a.get("brightness"), 1, 100, "brightness")
        return out
    if kind == "thermostat":
        out = {"type": kind}
        if a.get("target_f") not in (None, ""):
            out["target_f"] = _int(a.get("target_f"), 50, 90, "the thermostat temperature (°F)")
        if a.get("mode") not in (None, ""):
            mode = str(a["mode"])
            if mode not in DEVICE_STATES["thermostat"]:
                raise ValueError("the thermostat mode is heat, cool, auto or off")
            out["mode"] = mode
        if len(out) == 1:
            raise ValueError("a thermostat action sets a temperature or a mode")
        return out
    if kind == "house_mode":
        mode = str(a.get("mode") or "")
        if mode == "away":
            raise Refused("Rules don't put the house in away mode, because away mode can arm the alarm.")
        if mode not in ("home", "night"):
            raise ValueError("the house mode is home or night")
        return {"type": kind, "mode": mode}
    if kind == "say":
        return {"type": kind, "text": _text(a.get("text"), "what to say")}
    if kind == "notify":  # a line on the screen and the phone; nothing is spoken and nothing in the house changes
        return {"type": kind, "text": _text(a.get("text"), "what to tell you")}
    if kind in ("mail_summary", "next_event"):
        return {"type": kind}
    if kind == "wait":
        return {"type": kind, "min": _int(a.get("min"), 1, 120, "the wait (minutes)")}
    what = str(a.get("kind") or "")
    if what not in ("message", "money"):
        raise ValueError("an ask is about a message or money")
    return {"type": kind, "kind": what, "to": _text(a.get("to"), "who it's to", 80, required=False),
            "text": _text(a.get("text"), "what it's about")}


def _skip_quiet(obj: Mapping[str, Any]) -> bool:
    """A rule a sensor or a mail starts stays out of quiet hours unless the user says otherwise. A moment he picked
    (a time, sunset, an event), or him coming home or leaving, runs when it happens."""
    value = obj.get("skip_quiet")
    if value is None:
        return check_trigger(obj.get("trigger"))["type"] in ("device", "mail")
    if not isinstance(value, bool):
        raise ValueError("skip_quiet is true or false")
    return value


def validate(obj: Any) -> dict[str, Any]:
    """The rule's parts, checked and in the one shape the engine runs. Raises ValueError (or Refused)."""
    if not isinstance(obj, Mapping):
        raise ValueError("a rule is an object")
    conditions = obj.get("conditions") or []
    actions = obj.get("actions") or []
    if not isinstance(conditions, list) or len(conditions) > MAX_CONDITIONS:
        raise ValueError(f"a rule has at most {MAX_CONDITIONS} conditions")
    if not isinstance(actions, list) or not 1 <= len(actions) <= MAX_ACTIONS:
        raise ValueError(f"a rule does 1 to {MAX_ACTIONS} things")
    conds: list[dict[str, Any]] = [check_condition(c) for c in conditions]
    acts: list[dict[str, Any]] = [check_action(a) for a in actions]
    out: dict[str, Any] = {
        "trigger": check_trigger(obj.get("trigger")),
        "conditions": conds,
        "actions": acts,
        "delay_min": _int(obj.get("delay_min"), 0, 120, "the wait (minutes)"),
        "skip_quiet": _skip_quiet(obj),
        "cooldown_min": _int(obj.get("cooldown_min"), 1, 1440, "the cooldown (minutes)", default=5),
    }
    if all(a["type"] == "wait" for a in acts):
        raise ValueError("a rule does something besides waiting")
    if sum(int(a.get("min", 0)) for a in acts if a["type"] == "wait") > 240:
        raise ValueError("a rule waits 4 hours at most in all")
    kinds = {c["type"] for c in conds}
    if {"dark", "light"} <= kinds:
        raise ValueError("a rule can't need it to be both dark and light")
    return out


# ------------------------------------------------------------------ rooms
ALIASES = {"hall": "hallway", "living": "living_room", "lounge": "living_room", "front_porch": "porch",
           "garage": "gym"}


def resolve_rooms(rule: dict[str, Any], rooms: Mapping[str, str]) -> dict[str, Any]:
    """Match every room the rule names to one the house has ({key: name}). Raises ValueError naming the rooms."""
    if not rooms:
        named = [a for a in rule["actions"] if a["type"] == "light"] + [
            p for p in [rule["trigger"], *rule["conditions"]] if p.get("kind") in ("light", "motion")]
        if named:
            raise ValueError("I can't read the house right now, so I can't check the room names. Try again when it's "
                             "connected.")
        return rule

    def find(word: str, what: str) -> str:
        if word == "all" and what == "light":
            return word
        keys = {k.lower(): k for k in rooms}
        names = {re.sub(r"[^a-z0-9]+", "_", v.lower()).strip("_"): k for k, v in rooms.items()}
        for cand in (word, ALIASES.get(word, "")):
            if not cand:
                continue
            if cand in keys:
                return keys[cand]
            if cand in names:
                return names[cand]
        hits = sorted({k for k in rooms if word in k.lower() or word in re.sub(r"[^a-z0-9]+", "_", rooms[k].lower())})
        if len(hits) == 1:
            return hits[0]
        listed = ", ".join(sorted(rooms.values()))
        if hits:
            raise ValueError(f"\"{word.replace('_', ' ')}\" could be {', '.join(rooms[h] for h in hits)}. Say which.")
        raise ValueError(f"There's no {word.replace('_', ' ')} {what} here. The rooms are: {listed}.")

    out = {**rule, "actions": [dict(a) for a in rule["actions"]], "conditions": [dict(c) for c in rule["conditions"]],
           "trigger": dict(rule["trigger"])}
    for a in out["actions"]:
        if a["type"] == "light":
            a["room"] = find(a["room"], "light")
    for part in [out["trigger"], *out["conditions"]]:
        if part.get("kind") in ("light", "motion") and part["type"] in ("device",):
            part["id"] = find(part["id"], part["kind"])
    return out


# ------------------------------------------------------------------ plain words
def clock(hm: str) -> str:
    h, m = (int(x) for x in hm.split(":"))
    if (h, m) == (12, 0):
        return "noon"
    if (h, m) == (0, 0):
        return "midnight"
    return f"{h % 12 or 12}:{m:02d} {'AM' if h < 12 else 'PM'}"


def days_text(days: list[int]) -> str:
    if days == EVERY_DAY:
        return "every day"
    if days == WEEKDAYS:
        return "on weekdays"
    if days == WEEKEND:
        return "on weekends"
    return "on " + ", ".join(DAYS[d] for d in days)


def _minutes(n: int) -> str:
    n = abs(n)
    if n % 60 == 0 and n >= 60:
        return f"{n // 60} hour{'s' if n >= 120 else ''}"
    return f"{n} minute{'s' if n != 1 else ''}"


def _name(key: str, rooms: Mapping[str, str] | None) -> str:
    if rooms and key in rooms:
        return rooms[key]
    return key.replace("_", " ").capitalize()


def _device_text(part: dict[str, Any], state: str, rooms: Mapping[str, str] | None, trigger: bool) -> str:
    kind, ident = part["kind"], part["id"]
    if kind == "light":
        return f"the {_name(ident, rooms)} light {'turns' if trigger else 'is'} {state}"
    if kind == "motion":
        if trigger:
            return f"motion {'starts' if state == 'on' else 'stops'} in the {_name(ident, rooms)}"
        return f"there's {'motion' if state == 'on' else 'no motion'} in the {_name(ident, rooms)}"
    if kind == "door":
        door = _name(ident, {"front": "front door", "back": "back door"})
        return f"the {door} {'is ' if not trigger else ''}{state if not trigger else ('locks' if state == 'locked' else 'unlocks')}"
    if kind == "garage":
        return f"the garage {'opens' if trigger and state == 'open' else 'closes' if trigger else 'is ' + state}"
    if kind == "contact":
        return f"the {_name(ident, None).lower()} {('opens' if state == 'open' else 'closes') if trigger else 'is ' + state}"
    if kind == "plug":
        return f"the {_name(ident, None).lower()} plug {'turns' if trigger else 'is'} {state}"
    if kind == "pc":
        return f"the PC {('wakes up' if state == 'active' else 'goes idle') if trigger else 'is ' + ('in use' if state == 'active' else 'idle')}"
    if kind == "thermostat":
        return f"the thermostat {'switches to' if trigger else 'is on'} {state}"
    return f"the house {'goes into' if trigger else 'is in'} {state} mode"


def trigger_text(t: dict[str, Any], rooms: Mapping[str, str] | None = None) -> str:
    kind = t["type"]
    if kind == "time":
        return f"{days_text(t['days']).capitalize()} at {clock(t['at'])}"
    if kind == "sun":
        off = t["offset_min"]
        when = f"At {t['event']}" if not off else \
            f"{_minutes(off).capitalize()} {'before' if off < 0 else 'after'} {t['event']}"
        return when if t["days"] == EVERY_DAY else f"{when}, {days_text(t['days'])}"
    if kind == "device":
        return "When " + _device_text(t, t["to"], rooms, True)
    if kind == "presence":
        return "When you get home" if t["to"] == "home" else "When everyone has left"
    if kind == "calendar":
        what = f"an event matching \"{t['match']}\"" if t["match"] else "an event"
        edge = "starts" if t["when"] == "start" else "ends"
        off = t["offset_min"]
        if not off:
            return f"When {what} {edge}"
        return f"{_minutes(off).capitalize()} {'before' if off < 0 else 'after'} {what} {edge}"
    bits = [f"from \"{t['from']}\"" if t["from"] else "", f"about \"{t['about']}\"" if t["about"] else ""]
    return "When mail arrives " + " ".join(b for b in bits if b) if any(bits) else "When new mail arrives"


def condition_text(c: dict[str, Any], rooms: Mapping[str, str] | None = None) -> str:
    kind = c["type"]
    if kind == "dark":
        return "it's dark out"
    if kind == "light":
        return "it's light out"
    if kind == "between":
        return f"it's between {clock(c['start'])} and {clock(c['end'])}"
    if kind == "days":
        return f"it's {days_text(c['days']).replace('on ', '')}" if c["days"] != EVERY_DAY else "it's any day"
    if kind == "presence":
        return "someone is home" if c["is"] == "home" else "nobody is home"
    return _device_text(c, c["is"], rooms, False)


def action_text(a: dict[str, Any], rooms: Mapping[str, str] | None = None) -> str:
    kind = a["type"]
    if kind == "light":
        where = "all the lights" if a["room"] == "all" else f"the {_name(a['room'], rooms)} light"
        if not a["on"]:
            return f"turn off {where}"
        return f"turn on {where}" + (f" at {a['brightness']}%" if a.get("brightness") else "")
    if kind == "thermostat":
        parts = [f"{a['target_f']}°F" if "target_f" in a else "", a.get("mode", "")]
        return "set the thermostat to " + " and ".join(p for p in parts if p)
    if kind == "house_mode":
        return f"put the house in {a['mode']} mode"
    if kind == "say":
        return f"say \"{a['text']}\""
    if kind == "notify":
        return f"notify you: \"{a['text']}\""
    if kind == "mail_summary":
        return "show you what came in the mail"
    if kind == "next_event":
        return "show you what's next on your calendar"
    if kind == "wait":
        return f"wait {_minutes(a['min'])}"
    if kind != "ask":
        return "do something a rule can't do"
    if a.get("kind") == "message":
        return f"ask you before any message{' to ' + a['to'] if a['to'] else ''} (\"{a['text']}\"); it sends nothing"
    return f"ask you about the payment (\"{a['text']}\"); it pays nothing"


def readable(rule: dict[str, Any], rooms: Mapping[str, str] | None = None) -> str:
    """The one sentence the user approves: "When you get home, if it's dark out: turn on the Hallway light, then
    show you what came in the mail." """
    head = trigger_text(rule["trigger"], rooms)
    conds = [condition_text(c, rooms) for c in rule["conditions"]]
    if conds:
        head += ", if " + " and ".join(conds)
    acts = [action_text(a, rooms) for a in rule["actions"]]
    body = acts[0] if len(acts) == 1 else ", ".join(acts[:-1]) + ", then " + acts[-1]
    extra = []
    if rule.get("delay_min"):
        extra.append(f"It waits {_minutes(rule['delay_min'])} first and checks again.")
    if rule.get("skip_quiet"):
        extra.append("It doesn't run in quiet hours.")
    elif rule["trigger"]["type"] in ("device", "mail"):
        extra.append("It also runs in quiet hours.")
    end = "" if body.endswith(('."', '!"', '?"')) else "."  # a quoted notice already ends the sentence
    return f"{head}: {body}{end}" + (" " + " ".join(extra) if extra else "")
