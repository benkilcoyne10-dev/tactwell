"""Guardrails around a model's tool calls. Standard library only, no network, no clock or randomness of its own.

(a) select_tools      pick at most 10 tools for a turn from a registry, by domain keywords
(b) validate_args     check a call's arguments against a small JSON-schema subset
    retry_message     one message the model gets once, to fix its call
(c) loop_step         cap tool steps per turn and stop identical repeats
    breaker_record / breaker_route
                      after 5 failures in a row, send turns to the big model for 60 seconds
(d) parse_tool_calls  read a parallel tool_calls array (arguments as a JSON string or an object)

Every function is pure: state goes in and new state comes out, and time is passed in as `now` (seconds).
"""
import json
import math
import re
from collections import namedtuple

# BEGIN NAME
APP_NAME = "Tactwell"
# END NAME

MAX_TOOLS = 10
MAX_STEPS = 8
MAX_REPEATS = 2
FAILS_TO_TRIP = 5
TRIP_SECONDS = 60.0

# ---------- (a) choosing tools ----------

_WORD = re.compile(r"[a-z0-9]+(?:'[a-z]+)?")


def _words(text):
    return set(_WORD.findall((text or "").lower()))


def check_registry(registry):
    """Return a list of problems with the registry (empty when it's fine)."""
    problems, seen = [], set()
    if not isinstance(registry, list):
        return ["The registry must be a list of tools."]
    for i, t in enumerate(registry):
        if not isinstance(t, dict) or not isinstance(t.get("name"), str) or not t["name"]:
            problems.append(f"Tool {i} has no name.")
            continue
        if t["name"] in seen:
            problems.append(f"The tool {t['name']} is listed twice.")
        seen.add(t["name"])
        kws = t.get("keywords", [])
        if not isinstance(kws, list) or not all(isinstance(k, str) and k.strip() for k in kws):
            problems.append(f"The tool {t['name']} has bad keywords.")
        params = t.get("parameters", {"type": "object"})
        if not isinstance(params, dict) or params.get("type") != "object":
            problems.append(f"The tool {t['name']} needs parameters of type object.")
    return problems


def _score(tool, words, text_low):
    score = 0
    for kw in tool.get("keywords", []):
        k = kw.lower().strip()
        if " " in k:
            if re.search(r"\b" + re.escape(k) + r"\b", text_low):
                score += 2  # a phrase is a stronger sign than one word
        elif k in words:
            score += 1
    return score


def select_tools(registry, text, max_tools=MAX_TOOLS, always=()):
    """Names of the tools to offer this turn, best first, at most max_tools.

    Tools named in `always` come first and count toward the limit. Others are offered only when at least one of
    their keywords is in the text; ties keep registry order. Deterministic."""
    if max_tools < 1:
        return []
    text_low = (text or "").lower()
    words = _words(text_low)
    names = [t["name"] for t in registry]
    picked = [n for n in always if n in names][:max_tools]
    scored = []
    for order, t in enumerate(registry):
        if t["name"] in picked:
            continue
        s = _score(t, words, text_low)
        if s > 0:
            scored.append((-s, order, t["name"]))
    scored.sort()
    for _, _, name in scored:
        if len(picked) >= max_tools:
            break
        picked.append(name)
    return picked


def tools_for_model(registry, names):
    """The offered tools in the usual function-tool shape, in the order of `names`."""
    by = {t["name"]: t for t in registry}
    return [{"type": "function", "function": {"name": n, "description": by[n].get("description", ""),
                                              "parameters": by[n].get("parameters", {"type": "object"})}}
            for n in names if n in by]


# ---------- (b) checking arguments ----------

_TYPES = ("object", "array", "string", "integer", "number", "boolean", "null")


def _is_type(value, t):
    if t == "object":
        return isinstance(value, dict)
    if t == "array":
        return isinstance(value, list)
    if t == "string":
        return isinstance(value, str)
    if t == "boolean":
        return isinstance(value, bool)
    if t == "null":
        return value is None
    if isinstance(value, bool):
        return False
    if t == "integer":
        return isinstance(value, int) or (isinstance(value, float) and math.isfinite(value) and value.is_integer())
    if t == "number":
        return isinstance(value, (int, float)) and math.isfinite(value)
    return False


def _show(v):
    return json.dumps(v, ensure_ascii=False)


def validate_args(schema, args, path="arguments"):
    """Errors (plain sentences, each naming where) for `args` against a schema subset:
    type, required, properties, additionalProperties: false, enum, minimum, maximum, minLength, maxLength, items."""
    errors = []
    types = schema.get("type")
    if types is not None:
        tl = types if isinstance(types, list) else [types]
        if not any(_is_type(args, t) for t in tl):
            errors.append(f"{path} must be {' or '.join(tl)}, got {_kind(args)}.")
            return errors
    if "enum" in schema and args not in schema["enum"]:
        errors.append(f"{path} must be one of {', '.join(_show(e) for e in schema['enum'])}; got {_show(args)}.")
    if _is_type(args, "number"):
        if "minimum" in schema and args < schema["minimum"]:
            errors.append(f"{path} must be at least {schema['minimum']}; got {_show(args)}.")
        if "maximum" in schema and args > schema["maximum"]:
            errors.append(f"{path} must be at most {schema['maximum']}; got {_show(args)}.")
    if isinstance(args, str):
        if "minLength" in schema and len(args) < schema["minLength"]:
            errors.append(f"{path} must be at least {schema['minLength']} characters; got {len(args)}.")
        if "maxLength" in schema and len(args) > schema["maxLength"]:
            errors.append(f"{path} must be at most {schema['maxLength']} characters; got {len(args)}.")
    if isinstance(args, dict):
        props = schema.get("properties", {})
        for name in schema.get("required", []):
            if name not in args:
                errors.append(f"{path}.{name} is required and missing.")
        if schema.get("additionalProperties") is False:
            for name in sorted(set(args) - set(props)):
                errors.append(f"{path}.{name} is not an allowed argument.")
        for name, sub in props.items():
            if name in args and isinstance(sub, dict):
                errors.extend(validate_args(sub, args[name], f"{path}.{name}"))
    if isinstance(args, list) and isinstance(schema.get("items"), dict):
        for i, item in enumerate(args):
            errors.extend(validate_args(schema["items"], item, f"{path}[{i}]"))
    return errors


def _kind(v):
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "boolean"
    if isinstance(v, int):
        return "integer"
    if isinstance(v, float):
        return "number"
    if isinstance(v, str):
        return "string"
    if isinstance(v, list):
        return "array"
    if isinstance(v, dict):
        return "object"
    return type(v).__name__


def retry_message(tool_name, errors, schema, max_errors=5):
    """The one message sent back to the model so it can fix its call. Short, specific, and the same every time
    for the same input."""
    shown = errors[:max_errors]
    more = len(errors) - len(shown)
    lines = [f"Your call to {tool_name} was not run because its arguments are wrong:"]
    lines += [f"- {e}" for e in shown]
    if more > 0:
        lines.append(f"- and {more} more.")
    req = schema.get("required", [])
    if req:
        lines.append(f"Required arguments: {', '.join(req)}.")
    lines.append(f"Call {tool_name} once more with corrected arguments, or answer without it.")
    return "\n".join(lines)


# ---------- (c) loop cap and circuit breaker ----------

LoopState = namedtuple("LoopState", "steps last_key repeats")
LOOP_START = LoopState(0, None, 0)


def call_key(name, args):
    return name + "\x00" + json.dumps(args, sort_keys=True, ensure_ascii=False, default=str)


def loop_step(state, name, args, max_steps=MAX_STEPS, max_repeats=MAX_REPEATS):
    """Record one tool call in this turn. Returns (new_state, verdict, reason).
    verdict is "run" or "stop"; on "stop" the turn should end with an answer, not another call."""
    if state.steps >= max_steps:
        return state, "stop", f"Stopped after {max_steps} tool calls in one turn."
    key = call_key(name, args)
    repeats = state.repeats + 1 if key == state.last_key else 1
    new = LoopState(state.steps + 1, key, repeats)
    if repeats > max_repeats:
        return new, "stop", f"Stopped: {name} was called {repeats} times in a row with the same arguments."
    return new, "run", ""


BreakerState = namedtuple("BreakerState", "fails open_until")
BREAKER_START = BreakerState(0, None)


def breaker_record(state, ok, now, trip_after=FAILS_TO_TRIP, open_for=TRIP_SECONDS):
    """Record one turn's result on the small model. Five failures in a row open the breaker for 60 seconds.
    A success resets the count. Results recorded while it is open don't change it."""
    if state.open_until is not None and now < state.open_until:
        return state
    if ok:
        return BREAKER_START
    fails = state.fails + 1
    if fails >= trip_after:
        return BreakerState(0, now + open_for)
    return BreakerState(fails, None)


def breaker_route(state, now):
    """"large" while the breaker is open, otherwise "small" (the router's words for its two models)."""
    return "large" if state.open_until is not None and now < state.open_until else "small"


def breaker_remaining(state, now):
    if state.open_until is None or now >= state.open_until:
        return 0.0
    return state.open_until - now


# ---------- (d) reading tool calls ----------

ToolCall = namedtuple("ToolCall", "id name arguments error")


def parse_tool_calls(message, offered=None, max_calls=MAX_TOOLS):
    """Read message["tool_calls"] (a list; several calls run in parallel). Each item may be
    {"id", "type": "function", "function": {"name", "arguments": "<JSON text>"}} or the same with arguments as an
    object, or {"name", "arguments"} at the top level. Returns a list of ToolCall; a call that can't be used has
    an error sentence and arguments None. Calls past max_calls come back with an error, so each gets an answer."""
    raw = (message or {}).get("tool_calls") if isinstance(message, dict) else None
    if raw is None:
        return []
    if not isinstance(raw, list):
        return [ToolCall("call_0", "", None, "tool_calls must be a list.")]
    out, used = [], set()
    for i, item in enumerate(raw):
        cid = item.get("id") if isinstance(item, dict) else None
        if not isinstance(cid, str) or not cid or cid in used:
            cid = f"call_{i}"
            while cid in used:
                cid += "_"
        used.add(cid)
        if not isinstance(item, dict):
            out.append(ToolCall(cid, "", None, "Each tool call must be an object."))
            continue
        fn = item.get("function") if isinstance(item.get("function"), dict) else item
        name = fn.get("name")
        if not isinstance(name, str) or not name:
            out.append(ToolCall(cid, "", None, "The tool call has no name."))
            continue
        if i >= max_calls:
            out.append(ToolCall(cid, name, None, f"Only {max_calls} tool calls can run at once; this one was not run."))
            continue
        if offered is not None and name not in offered:
            out.append(ToolCall(cid, name, None, f"There's no tool called {name} this turn."))
            continue
        args = fn.get("arguments", {})
        if args is None or args == "":
            args = {}
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except ValueError as e:
                out.append(ToolCall(cid, name, None, f"The arguments for {name} aren't valid JSON ({e.msg})."))
                continue
        if not isinstance(args, dict):
            out.append(ToolCall(cid, name, None, f"The arguments for {name} must be a JSON object."))
            continue
        out.append(ToolCall(cid, name, args, None))
    return out


# E2E FIX 4: small models fill in a time or a device the user never said. Check the call against the user's words.
_TIME_WORDS = re.compile(r"\b(\d{1,2}(:\d\d)?\s*(am|pm)?|noon|midnight|tonight|tomorrow|today|morning|afternoon|"
                         r"evening|night|monday|tuesday|wednesday|thursday|friday|saturday|sunday|weekend|"
                         r"minutes?|hours?|mins?|hrs?|week|month|o'?clock)\b")


_SAME = {"unlock": "lock", "lights": "light", "lamps": "lamp"}


def _stem(w):
    return w[:-1] if len(w) > 3 and w.endswith("s") else w


def grounded(name, args, user_text, ctx):
    """A retry note when the call rests on something the user didn't say, else None."""
    low = (user_text or "").lower()
    if name == "set_reminder" and not _TIME_WORDS.search(low):
        return ("The user didn't say when. Don't guess a time: ask them when, in plain words, without a tool.")
    if name == "control_device" and ctx and ctx.get("devices"):
        said = set(_stem(_SAME.get(w, w)) for w in _words(low))
        named = {d["id"]: set(_stem(w) for w in _words(d["name"])) for d in ctx["devices"]}
        pick = args.get("device")
        if pick in named and named[pick] <= said:
            return None                          # every word of its name was said
        left = said - set().union(*[ws for ws in named.values() if ws <= said])   # words a fully named device used
        part = {i: len(ws & left) for i, ws in named.items() if not ws <= said and ws & left}
        best = max(part.values()) if part else 0
        if pick in part and part[pick] == best and list(part.values()).count(best) == 1:
            return None                          # the only device the user's words point to
        return ("The user's words could mean %s. Don't pick one: ask which device they mean, in plain words, "
                "without a tool." % ("more than one device" if list(part.values()).count(best) > 1
                                     else "no listed device"))
    return None
