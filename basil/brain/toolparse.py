"""Extract tool calls from small local model replies (Qwen3 / Qwen3.5 / Llama 3.2 styles).

Standard library only. The main entry point is parse(reply, tools).

What it understands:
  - <tool_call>{"name": ..., "arguments": {...}}</tool_call>   (Qwen style; several in one reply)
  - bare JSON: {"name": ..., "arguments"|"parameters": {...}}  (Llama 3.2 style), also a JSON list of them,
    also inside a ```json code fence, also after a <|python_tag|> marker
  - pythonic calls: [get_weather(city="Paris"), set_timer(minutes=5)]   (Llama 3.2 lightweight style;
    literal values only, read with ast, never evaluated)
  - <think>...</think> blocks are removed first; calls written inside thinking are never returned.
    An unclosed <think> hides everything after it.

Safety rules (the point of this module):
  - A half call is never returned: unclosed <tool_call>, truncated or malformed JSON, a call with no name.
  - Unknown tool names are refused, never guessed.
  - Duplicate JSON keys, NaN/Infinity, non-object arguments, and arguments that fail the tool's
    simple schema are refused.
  - Hard limits on reply size, number of calls and nesting depth.

Result fields:
  calls     calls that are complete, known and valid, in order. Only these may be run.
  rejected  list of (reason, snippet) for everything refused
  complete  False when anything looked like a call but was cut off or refused; a cautious caller
            can then run nothing and ask the model again
  text      the reply with thinking and call markup removed (what may be shown or spoken)
"""
import ast
import json
import re

MAX_REPLY_CHARS = 64 * 1024
MAX_CALLS = 8
MAX_DEPTH = 8
MAX_SNIPPET = 80

THINK_TAGS = ("think", "thinking", "reasoning")
_THINK_BLOCK = re.compile(r"<(%s)>.*?</\1>" % "|".join(THINK_TAGS), re.S | re.I)
_THINK_OPEN = re.compile(r"<(%s)>" % "|".join(THINK_TAGS), re.I)
_STRAY_THINK_CLOSE = re.compile(r"</(%s)>" % "|".join(THINK_TAGS), re.I)
_TOOL_BLOCK = re.compile(r"<tool_call>(.*?)</tool_call>", re.S)
_TOOL_OPEN = re.compile(r"<tool_call>", re.S)
_FENCE = re.compile(r"```(?:json|tool_call|tool)?\s*\n?(.*?)```", re.S | re.I)
_PY_TAG = "<|python_tag|>"
_END_TAGS = ("<|eom_id|>", "<|eot_id|>", "<|im_end|>")
_PY_CALL_LIST = re.compile(r"^\s*\[\s*[A-Za-z_][A-Za-z0-9_.]*\s*\(.*\)\s*\]\s*$", re.S)


class Result:
    def __init__(self):
        self.calls = []
        self.rejected = []
        self.complete = True
        self.text = ""

    def reject(self, reason, snippet=""):
        snippet = " ".join(str(snippet).split())
        if len(snippet) > MAX_SNIPPET:
            snippet = snippet[:MAX_SNIPPET] + "..."
        self.rejected.append((reason, snippet))
        self.complete = False

    def as_dict(self):
        return {"calls": self.calls, "rejected": [list(r) for r in self.rejected],
                "complete": self.complete, "text": self.text}


class _Bad(ValueError):
    pass


def _no_dupes(pairs):
    out = {}
    for k, v in pairs:
        if k in out:
            raise _Bad("duplicate key")
        out[k] = v
    return out


def _no_constants(name):
    raise _Bad("not a number: " + name)


def _depth(obj, d=0):
    if d > MAX_DEPTH:
        raise _Bad("nested too deep")
    if isinstance(obj, dict):
        for v in obj.values():
            _depth(v, d + 1)
    elif isinstance(obj, list):
        for v in obj:
            _depth(v, d + 1)


def _too_deep(s, i=0):
    """Whether the JSON value starting at s[i] nests deeper than MAX_DEPTH, read from the brackets before any parse.
    The parser's own recursion limit differs by system (macOS hit a different one first and said "bad JSON"), so a
    deep reply is refused here, for the same reason everywhere. Stops where that value closes."""
    depth, in_str, esc = 0, False, False
    for ch in s[i:]:
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
        elif ch == '"':
            in_str = True
        elif ch in "[{":
            depth += 1
            if depth > MAX_DEPTH + 1:  # a container at _depth's level MAX_DEPTH + 1, which _depth refuses
                return True
        elif ch in "]}":
            depth -= 1
            if depth <= 0:
                return False
    return False


def _loads(s):
    s0 = s.lstrip()
    if s0[:1] in ("[", "{") and _too_deep(s0):
        raise _Bad("nested too deep")
    try:
        obj = json.loads(s, object_pairs_hook=_no_dupes, parse_constant=_no_constants)
    except _Bad:
        raise
    except RecursionError:
        raise _Bad("nested too deep")
    except ValueError as e:
        raise _Bad("bad JSON") from e
    _depth(obj)
    return obj


def strip_thinking(reply):
    """Remove reasoning blocks. Returns (text, had_unclosed_block)."""
    text = _THINK_BLOCK.sub("", reply)
    m = _THINK_OPEN.search(text)
    unclosed = bool(m)
    if m:
        text = text[:m.start()]
    # A lone closing tag means the opening was before this reply (some templates prefill it):
    # everything up to it was thinking.
    m = None
    for m in _STRAY_THINK_CLOSE.finditer(text):
        pass
    if m:
        text = text[m.end():]
    return text, unclosed


def _schema_problem(args, schema):
    if not schema:
        return None
    props = schema.get("properties", {})
    for key in schema.get("required", []):
        if key not in args:
            return "missing argument " + key
    if schema.get("additionalProperties") is False:
        for key in args:
            if key not in props:
                return "unexpected argument " + key
    types = {"string": str, "integer": int, "number": (int, float), "boolean": bool,
             "object": dict, "array": list}
    for key, val in args.items():
        spec = props.get(key)
        if not spec or "type" not in spec:
            continue
        want = types.get(spec["type"])
        if want is None:
            continue
        if isinstance(val, bool) and spec["type"] in ("integer", "number"):
            return "argument %s should be %s" % (key, spec["type"])
        if not isinstance(val, want):
            return "argument %s should be %s" % (key, spec["type"])
        if "enum" in spec and val not in spec["enum"]:
            return "argument %s is not one of the allowed values" % key
    return None


def _accept(obj, tools, res, snippet):
    """Validate one call object and add it to res.calls, or reject it."""
    if not isinstance(obj, dict):
        res.reject("call is not an object", snippet)
        return
    if obj.get("type") == "function" and isinstance(obj.get("function"), dict):
        obj = obj["function"]
    name = obj.get("name")
    if not isinstance(name, str) or not name.strip():
        res.reject("call has no name", snippet)
        return
    name = name.strip()
    keys = [k for k in ("arguments", "parameters", "args") if k in obj]
    if len(keys) > 1:
        res.reject("call has two argument fields", snippet)
        return
    args = obj[keys[0]] if keys else {}
    if isinstance(args, str):
        try:
            args = _loads(args) if args.strip() else {}
        except _Bad:
            res.reject("arguments are not valid JSON", snippet)
            return
    if args is None:
        args = {}
    if not isinstance(args, dict):
        res.reject("arguments are not an object", snippet)
        return
    if name not in tools:
        res.reject("unknown tool " + name[:40], snippet)
        return
    problem = _schema_problem(args, tools[name] if isinstance(tools, dict) else None)
    if problem:
        res.reject(problem, snippet)
        return
    if len(res.calls) >= MAX_CALLS:
        res.reject("too many calls", snippet)
        return
    res.calls.append({"name": name, "arguments": args})


def _accept_json_text(s, tools, res):
    s = s.strip()
    for t in _END_TAGS:
        s = s.replace(t, "")
    s = s.strip()
    if not s:
        res.reject("empty call", "")
        return
    try:
        obj = _loads(s)
    except _Bad as e:
        reason = str(e) if str(e) in ("duplicate key", "nested too deep") or str(e).startswith("not a number") \
            else "malformed or cut-off JSON"
        res.reject(reason, s)
        return
    if isinstance(obj, list):
        if not obj:
            res.reject("empty call list", s)
        for item in obj:
            _accept(item, tools, res, json.dumps(item)[:MAX_SNIPPET] if not isinstance(item, str) else item)
    else:
        _accept(obj, tools, res, s)


# ---- pythonic calls: [name(arg=literal, ...), ...] ----

def _literal(node):
    try:
        val = ast.literal_eval(node)
    except (ValueError, SyntaxError, TypeError, MemoryError, RecursionError):
        raise _Bad("not a plain value")
    _depth(val)
    return val


def _parse_pythonic(s, tools, res):
    try:
        tree = ast.parse(s.strip(), mode="eval")
    except (SyntaxError, ValueError, MemoryError, RecursionError):
        res.reject("malformed or cut-off call list", s)
        return
    if not isinstance(tree.body, ast.List):
        res.reject("malformed call list", s)
        return
    for el in tree.body.elts:
        snippet = s[:MAX_SNIPPET]
        if not (isinstance(el, ast.Call) and isinstance(el.func, ast.Name)) or el.args:
            res.reject("call list item is not name(key=value)", snippet)
            continue
        try:
            args = {}
            for kw in el.keywords:
                if kw.arg is None or kw.arg in args:
                    raise _Bad("bad keyword")
                args[kw.arg] = _literal(kw.value)
        except _Bad:
            res.reject("argument is not a plain value", snippet)
            continue
        _accept({"name": el.func.id, "arguments": args}, tools, res, snippet)


# ---- bare JSON inside prose ----

def _looks_like_call(obj):
    if isinstance(obj, list):
        return bool(obj) and all(_looks_like_call(o) for o in obj)
    if isinstance(obj, dict) and obj.get("type") == "function" and isinstance(obj.get("function"), dict):
        return True
    return isinstance(obj, dict) and "name" in obj and (
        "arguments" in obj or "parameters" in obj or "args" in obj or obj.get("type") == "function")


def _scan_bare_json(text, tools, res):
    """Find JSON call objects in prose. Returns text with the found calls removed."""
    out, i, n = [], 0, len(text)
    dec = json.JSONDecoder(object_pairs_hook=_no_dupes, parse_constant=_no_constants)
    while i < n:
        j = min([k for k in (text.find("{", i), text.find("[", i)) if k != -1], default=-1)
        if j == -1:
            out.append(text[i:])
            break
        out.append(text[i:j])
        if _too_deep(text, j):
            res.reject("nested too deep", text[j:])
            return "".join(out)
        try:
            obj, end = dec.raw_decode(text, j)
            _depth(obj)
        except RecursionError:
            res.reject("nested too deep", text[j:])
            return "".join(out)
        except (_Bad, ValueError):
            # An opening brace that starts what looks like a call but never closes is a half call.
            rest = text[j:]
            if re.match(r'[\[{]\s*\{?\s*"(name|type)"\s*:', rest):
                res.reject("malformed or cut-off JSON", rest)
                return "".join(out)
            out.append(text[j])
            i = j + 1
            continue
        if _looks_like_call(obj):
            if isinstance(obj, list):
                for item in obj:
                    _accept(item, tools, res, text[j:end])
            else:
                _accept(obj, tools, res, text[j:end])
        else:
            out.append(text[j:end])
        i = end
    return "".join(out)


def parse(reply, tools):
    """Parse one model reply. tools: dict name -> simple JSON schema (or None), or a set of names."""
    res = Result()
    if not isinstance(reply, str):
        res.reject("reply is not text", "")
        return res
    if len(reply) > MAX_REPLY_CHARS:
        res.reject("reply too long", reply[:MAX_SNIPPET])
        return res
    if not isinstance(tools, dict):
        tools = {t: None for t in tools}

    text, unclosed = strip_thinking(reply)
    if unclosed:
        # Thinking never closed: the reply was cut off inside reasoning. Nothing after it is trusted.
        res.complete = False
        res.rejected.append(("reply ended inside a thinking block", ""))

    # 1. Qwen <tool_call> blocks
    if "<tool_call>" in text:
        pieces = []
        last = 0
        for m in _TOOL_BLOCK.finditer(text):
            pieces.append(text[last:m.start()])
            _accept_json_text(m.group(1), tools, res)
            last = m.end()
        tail = text[last:]
        m = _TOOL_OPEN.search(tail)
        if m:
            res.reject("tool call was cut off", tail[m.end():])
            tail = tail[:m.start()]
        pieces.append(tail)
        text = "".join(pieces).replace("</tool_call>", "")
        res.text = text.strip()
        return res

    # 2. Llama <|python_tag|> marker: everything after it is the call
    if _PY_TAG in text:
        before, _, after = text.partition(_PY_TAG)
        _accept_json_text(after, tools, res)
        res.text = before.strip()
        return res

    # 3. code fences holding a call
    def fence(m):
        body = m.group(1)
        try:
            obj = _loads(body)
        except _Bad:
            if re.match(r'\s*[\[{]\s*\{?\s*"(name|type)"\s*:', body):
                res.reject("malformed or cut-off JSON", body)
                return ""
            return m.group(0)
        if _looks_like_call(obj):
            _accept_json_text(body, tools, res)
            return ""
        return m.group(0)

    text = _FENCE.sub(fence, text)
    if text.count("```") % 2 == 1:
        k = text.rfind("```")
        if re.match(r'```(?:json)?\s*[\[{]', text[k:]):
            res.reject("code block with a call was cut off", text[k:])
            text = text[:k]

    # 4. pythonic call list as the whole reply
    stripped = text.strip()
    if _PY_CALL_LIST.match(stripped):
        _parse_pythonic(stripped, tools, res)
        res.text = ""
        return res
    if re.match(r"^\s*\[\s*[A-Za-z_][A-Za-z0-9_.]*\s*\(", stripped) and not stripped.endswith("]"):
        res.reject("call list was cut off", stripped)
        res.text = ""
        return res

    # 5. bare JSON calls anywhere in the text
    text = _scan_bare_json(text, tools, res)
    res.text = " ".join(text.split())
    return res


def main(argv):
    import sys
    if len(argv) != 2:
        print("usage: python toolparse.py TOOLS.json REPLY.txt   (prints the result as JSON)")
        return 2
    with open(argv[0], encoding="utf-8") as f:
        tools = json.load(f)
    if isinstance(tools, list):
        tools = {t["name"]: t.get("parameters") for t in tools}
    with open(argv[1], encoding="utf-8") as f:
        reply = f.read()
    print(json.dumps(parse(reply, tools).as_dict(), indent=1))
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main(sys.argv[1:]))
