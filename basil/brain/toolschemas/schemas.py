"""Tool-call schemas for Ollama structured output, a small validator, and fixes for common slips.

Library:
  load()                      the 20 tools from tools.json
  validate(schema, value)     list of Problem(path, kind, msg); empty means valid
  lint(tools)                 problems with the tool list itself
  call_format(tools)          one schema for "format": the model answers {"tool": ..., "args": {...}}
                              or {"tool": "none", "reply": "..."}
  pick_format(tools)          two-step mode, step 1: just pick the tool (simpler grammar)
  args_format(tool)           two-step mode, step 2: the tool's own arguments
  coerce(tool, args)          fix renamed arguments and numbers sent as text; returns (args, fixes)
  check_call(tools, answer)   parse the model's answer and return (tool, args, fixes, problems)

CLI:
  python schemas.py lint
  python schemas.py format [--two-step] [names...]   print a format schema
  python schemas.py check '<json answer>'            exit 1 if the answer is not a valid call
"""
import json
import os
import re
import sys
from collections import namedtuple

HERE = os.path.dirname(os.path.abspath(__file__))
Problem = namedtuple("Problem", "path kind msg")
# keywords this validator understands; lint() refuses any other, so every schema is checked the same way here
KEYWORDS = {"type", "description", "properties", "required", "additionalProperties", "enum", "const",
            "minimum", "maximum", "minLength", "maxLength", "pattern", "items", "minItems", "maxItems", "anyOf"}
NAME = re.compile(r"^[a-z][a-z0-9_]{2,39}$")
MAX_TOOLS = 20


def load(path=None):
    with open(path or os.path.join(HERE, "tools.json"), encoding="utf-8") as f:
        return json.load(f)["tools"]


def _type_ok(v, t):
    if t == "integer":
        return isinstance(v, int) and not isinstance(v, bool)
    if t == "number":
        return isinstance(v, (int, float)) and not isinstance(v, bool)
    return {"string": str, "boolean": bool, "object": dict, "array": list}.get(t, type(None)) is type(v) \
        if t != "null" else v is None


def validate(schema, value, path="args"):
    out = []
    if "anyOf" in schema:
        best = None
        for sub in schema["anyOf"]:
            errs = validate(sub, value, path)
            if not errs:
                return []
            if best is None or len(errs) < len(best):
                best = errs
        return best
    if "const" in schema and value != schema["const"]:
        return [Problem(path, "const", f"must be {schema['const']!r}")]
    t = schema.get("type")
    if t and not _type_ok(value, t):
        return [Problem(path, "type", f"must be {t}, got {type(value).__name__} {value!r}"[:120])]
    if "enum" in schema and value not in schema["enum"]:
        return [Problem(path, "enum", f"{value!r} is not one of {schema['enum']}"[:160])]
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            out.append(Problem(path, "range", f"{value} is below {schema['minimum']}"))
        if "maximum" in schema and value > schema["maximum"]:
            out.append(Problem(path, "range", f"{value} is above {schema['maximum']}"))
    if isinstance(value, str):
        if len(value) < schema.get("minLength", 0):
            out.append(Problem(path, "length", "is empty" if not value else "is too short"))
        if "maxLength" in schema and len(value) > schema["maxLength"]:
            out.append(Problem(path, "length", f"is longer than {schema['maxLength']}"))
        if "pattern" in schema and not re.search(schema["pattern"], value):
            out.append(Problem(path, "pattern", f"{value!r} is not in the right form"[:120]))
    if isinstance(value, dict):
        props = schema.get("properties", {})
        for k in schema.get("required", []):
            if k not in value:
                out.append(Problem(f"{path}.{k}", "missing", "is required"))
        for k, v in value.items():
            if k in props:
                out += validate(props[k], v, f"{path}.{k}")
            elif schema.get("additionalProperties") is False:
                out.append(Problem(f"{path}.{k}", "extra", "is not an argument of this tool"))
    if isinstance(value, list):
        if len(value) < schema.get("minItems", 0) or len(value) > schema.get("maxItems", 10 ** 9):
            out.append(Problem(path, "length", "wrong number of items"))
        if "items" in schema:
            for n, v in enumerate(value):
                out += validate(schema["items"], v, f"{path}[{n}]")
    return out


def _walk(schema, path):
    yield path, schema
    for k, sub in schema.get("properties", {}).items():
        yield from _walk(sub, f"{path}.{k}")
    if "items" in schema:
        yield from _walk(schema["items"], path + "[]")
    for n, sub in enumerate(schema.get("anyOf", [])):
        yield from _walk(sub, f"{path}|{n}")


def lint(tools):
    p = []
    if len(tools) > MAX_TOOLS:
        p.append(f"{len(tools)} tools; at most {MAX_TOOLS}")
    seen = set()
    for t in tools:
        n = t["name"]
        if not NAME.match(n):
            p.append(f"{n}: name must be snake_case, 3 to 40 characters")
        if n in seen or n == "none":
            p.append(f"{n}: name used twice or reserved")
        seen.add(n)
        if not t.get("description"):
            p.append(f"{n}: no description")
        ps = t["parameters"]
        if ps.get("type") != "object" or ps.get("additionalProperties") is not False:
            p.append(f"{n}: parameters must be an object with additionalProperties false")
        for r in ps.get("required", []):
            if r not in ps.get("properties", {}):
                p.append(f"{n}: required '{r}' is not a property")
        for path, sch in _walk(ps, n):
            for k in sch:
                if k not in KEYWORDS:
                    p.append(f"{path}: keyword '{k}' is not supported here")
            if sch.get("type") in ("integer", "number") and ("minimum" not in sch or "maximum" not in sch):
                p.append(f"{path}: number with no minimum and maximum")
            if sch.get("type") == "string" and "enum" not in sch and "maxLength" not in sch and "pattern" not in sch:
                p.append(f"{path}: free text with no maxLength")
            if "pattern" in sch:
                if not (sch["pattern"].startswith("^") and sch["pattern"].endswith("$")):
                    p.append(f"{path}: pattern must be anchored with ^ and $")
                try:
                    re.compile(sch["pattern"])
                except re.error as e:
                    p.append(f"{path}: bad pattern ({e})")
        for a, real in t.get("aliases", {}).items():
            if real not in ps.get("properties", {}):
                p.append(f"{n}: alias '{a}' points to unknown argument '{real}'")
            if a in ps.get("properties", {}):
                p.append(f"{n}: alias '{a}' is also a real argument")
        for ex in t["examples"]["good"]:
            for e in validate(ps, ex):
                p.append(f"{n}: good example {ex} fails: {e.path} {e.msg}")
        for ex in t["examples"]["bad"]:
            if not validate(ps, ex):
                p.append(f"{n}: bad example {ex} passes")
    return p


def call_format(tools, allow_reply=True):
    opts = [{"type": "object", "properties": {"tool": {"const": t["name"]}, "args": t["parameters"]},
             "required": ["tool", "args"], "additionalProperties": False} for t in tools]
    if allow_reply:
        opts.append({"type": "object", "properties": {"tool": {"const": "none"},
                                                      "reply": {"type": "string", "maxLength": 2000}},
                     "required": ["tool", "reply"], "additionalProperties": False})
    return {"anyOf": opts}


def pick_format(tools, allow_reply=True):
    names = [t["name"] for t in tools] + (["none"] if allow_reply else [])
    props = {"tool": {"type": "string", "enum": names}}
    if allow_reply:
        props["reply"] = {"type": "string", "maxLength": 2000}
    return {"type": "object", "properties": props, "required": ["tool"], "additionalProperties": False}


def args_format(tool):
    return tool["parameters"]


NUM = re.compile(r"^\s*-?\d+(\.\d+)?\s*%?\s*$")


def coerce(tool, args):
    """Fix two slips small models make: a renamed argument, and a number sent as text ("40" or "40%").

    Returns (new_args, fixes). Nothing is guessed: an alias is used only if the real name is absent, and text
    is turned into a number only when it is a plain number.
    """
    props = tool["parameters"].get("properties", {})
    out, fixes = {}, []
    for k, v in args.items():
        real = tool.get("aliases", {}).get(k)
        if real and real not in args and real not in out:
            fixes.append(("arg_alias", f"{k} -> {real}"))
            k = real
        sch = props.get(k, {})
        if sch.get("type") in ("integer", "number") and isinstance(v, str) and NUM.match(v):
            num = float(v.strip().rstrip("%").strip())
            if sch["type"] == "integer" and num.is_integer():
                num = int(num)
            if sch["type"] == "number" or isinstance(num, int):
                fixes.append(("string_number", f"{k}: {v!r} -> {num!r}"))
                v = num
        if sch.get("type") == "boolean" and isinstance(v, str) and v.lower() in ("true", "false"):
            fixes.append(("string_bool", f"{k}: {v!r}"))
            v = v.lower() == "true"
        out[k] = v
    return out, fixes


def check_call(tools, answer):
    """answer: the model's raw text or a parsed dict. Returns (tool_name, args, fixes, problems)."""
    by = {t["name"]: t for t in tools}
    if isinstance(answer, str):
        try:
            answer = json.loads(answer)
        except ValueError as e:
            return None, None, [], [Problem("answer", "not_json", str(e)[:80])]
    if not isinstance(answer, dict) or "tool" not in answer:
        return None, None, [], [Problem("answer", "shape", "must be an object with a tool field")]
    name = answer["tool"]
    if name == "none":
        reply = answer.get("reply")
        if not isinstance(reply, str) or not reply.strip():
            return "none", None, [], [Problem("reply", "missing", "a no-tool answer needs a reply")]
        return "none", None, [], []
    if name not in by:
        return name, None, [], [Problem("tool", "unknown_tool", f"{name!r} is not offered")]
    args = answer.get("args", {})
    if not isinstance(args, dict):
        return name, None, [], [Problem("args", "type", "must be an object")]
    args, fixes = coerce(by[name], args)
    return name, args, fixes, validate(by[name]["parameters"], args)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    tools = load()
    if not argv or argv[0] == "lint":
        p = lint(tools)
        for x in p:
            print(x)
        print(f"{len(tools)} tools: {len(p)} problem(s)")
        return 1 if p else 0
    if argv[0] == "format":
        names = [a for a in argv[1:] if not a.startswith("--")]
        pick = [t for t in tools if not names or t["name"] in names]
        f = pick_format(pick) if "--two-step" in argv else call_format(pick)
        print(json.dumps(f, indent=1))
        return 0
    if argv[0] == "check" and len(argv) > 1:
        name, args, fixes, probs = check_call(tools, argv[1])
        print(json.dumps({"tool": name, "args": args, "fixes": fixes,
                          "problems": [p._asdict() for p in probs]}))
        return 1 if probs else 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())
