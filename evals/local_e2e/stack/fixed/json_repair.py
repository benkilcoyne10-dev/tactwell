"""Repair a local model's broken tool-call output, when that is safe. Standard library only.

    python json_repair.py < answer.txt                 print what was read, as JSON
    python json_repair.py --tools tools.json < answer.txt   also check tool names and required arguments

What it fixes, each only outside quoted strings:
  - prose before or after the JSON, and markdown code fences
  - single-quoted strings and keys, and Python's True, False and None
  - a comma before a closing brace or bracket
  - closing braces or brackets missing at the very end (a cut-off answer), when nothing else is missing
  - two or more calls glued together ({...}{...}, one per line, or one per code fence)
  - arguments sent as a JSON string, and "parameters" used for "arguments"

What it refuses (status "refused", with the reason), because a guess could do the wrong thing:
  - no JSON at all, or JSON it can't read after the fixes above
  - an answer cut off inside a string, after a key, or after a colon (the rest would have to be made up)
  - a key given twice with different values
  - a reply and a tool call in the same answer, or two different replies
  - a call with no tool name, a tool that isn't offered, or a required argument that is missing
  - more calls than the limit

It never adds an argument or a value. Missing ones are a refusal, so the caller can ask the model again or
ask the user.
"""
import argparse
import json
import re
import sys

# BEGIN NAME
APP_NAME = "Tactwell"
# END NAME

MAX_CALLS = 8
MAX_CHARS = 100_000
FENCE = re.compile(r"```[A-Za-z0-9_-]*[ \t]*\n?(.*?)```", re.S)
OPEN_FENCE = re.compile(r"```[A-Za-z0-9_-]*[ \t]*\n?(.*)\Z", re.S)
PY_WORDS = {"True": "true", "False": "false", "None": "null"}


class Refused(Exception):
    pass


def result(status, calls=None, reply=None, fixes=(), reason=""):
    return {"status": status, "calls": calls or [], "reply": reply, "fixes": list(fixes), "reason": reason}


# ---- text-level fixes -----------------------------------------------------------------------------------------
def scan(text):
    """Walk the text once, outside and inside strings. Returns (pieces, state):
    single-quoted strings become double-quoted ones, Python literals become JSON ones, and commas before a closer
    are dropped. state says whether the text ended inside a string, the open brackets, and the fixes made."""
    out, stack, fixes = [], [], set()
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if ch in "\"'":
            quote, j, buf = ch, i + 1, []
            closed = False
            while j < n:
                c = text[j]
                if c == "\\" and j + 1 < n:
                    nxt = text[j + 1]
                    if quote == "'" and nxt == "'":
                        buf.append("'")
                    else:
                        buf.append(c + nxt)
                    j += 2
                    continue
                if c == quote:
                    closed = True
                    break
                if quote == "'" and c == '"':
                    buf.append('\\"')
                else:
                    buf.append(c)
                j += 1
            if not closed:
                return out, {"in_string": quote, "stack": stack, "fixes": fixes}
            if quote == "'":
                fixes.add("single quotes changed to double quotes")
            out.append('"' + "".join(buf) + '"')
            i = j + 1
            continue
        if ch in "{[":
            stack.append(ch)
        elif ch in "}]":
            want = "{" if ch == "}" else "["
            if not stack or stack[-1] != want:
                raise Refused("a closing %s doesn't match what was opened" % ch)
            stack.pop()
            k = len(out) - 1
            while k >= 0 and out[k].isspace():
                k -= 1
            if k >= 0 and out[k] == ",":
                del out[k]
                fixes.add("comma before a closing bracket removed")
            if not stack:  # one whole value done: skip any prose up to the next value, or stop
                out.append(ch)
                j = i + 1
                while j < n and text[j].isspace():
                    j += 1
                if j < n and text[j] not in "{[":
                    nxt = re.search(r"[{\[]", text[j:])
                    fixes.add("text around the JSON removed")
                    if not nxt:
                        return out, {"in_string": False, "stack": stack, "fixes": fixes}
                    j += nxt.start()
                out.append(" ")
                i = j
                continue
        elif ch.isalpha():
            m = re.match(r"[A-Za-z_]\w*", text[i:])
            word = m.group(0)
            if word in PY_WORDS:
                out.append(PY_WORDS[word])
                fixes.add("Python True/False/None changed to JSON")
            else:
                out.append(word)
            i += len(word)
            continue
        out.append(ch)
        i += 1
    return out, {"in_string": False, "stack": stack, "fixes": fixes}


def close_cut_off(pieces, state):
    """Add the missing closers at the end, when the answer was only cut off between values."""
    if state["in_string"] == "'":
        raise Refused("a single-quoted string isn't closed or has an apostrophe in it, so where it ends isn't clear")
    if state["in_string"]:
        raise Refused("the answer stops inside a string, so the rest of it is unknown")
    text = "".join(pieces).rstrip()
    if not state["stack"]:
        return text, False
    if text.endswith(","):
        text = text[:-1].rstrip()
    if text.endswith(":"):
        raise Refused("the answer stops after a key, so its value is unknown")
    # stopping right after a key inside an object ({"a": 1, "b") means a value is missing
    if state["stack"][-1] == "{" and re.search(r'[{,]\s*"(?:[^"\\]|\\.)*"\Z', text):
        raise Refused("the answer stops after a key, so its value is unknown")
    closers = "".join("}" if c == "{" else "]" for c in reversed(state["stack"]))
    return text + closers, True


def json_objects(text):
    """Every top-level JSON value in the text, in order, with prose between them skipped. Duplicate keys with
    different values are refused."""
    def pairs(items):
        d = {}
        for k, v in items:
            if k in d and d[k] != v:
                raise Refused("the key %r is given twice with different values" % k)
            d[k] = v
        return d
    dec = json.JSONDecoder(object_pairs_hook=pairs)
    found, i, skipped = [], 0, False
    while i < len(text):
        if text[i] in "{[":
            try:
                obj, end = dec.raw_decode(text, i)
            except ValueError:
                return found, text[i:], skipped
            found.append(obj)
            i = end
            continue
        if not text[i].isspace():
            skipped = True
        i += 1
    return found, "", skipped


def candidates(text):
    """Split off code fences. Returns the JSON-bearing pieces and whether a fence was removed."""
    fenced = [m.group(1) for m in FENCE.finditer(text)]
    if fenced:
        return [f for f in fenced if "{" in f or "[" in f] or fenced, True
    m = OPEN_FENCE.search(text)
    if m:  # an opening fence with no close: the answer was cut off inside it
        return [m.group(1)], True
    return [text], False


def read_piece(piece):
    """JSON values from one piece of text, with the text fixes applied when plain reading fails."""
    fixes = []
    found, rest, skipped = json_objects(piece)
    start = re.search(r"[{\[]", piece)
    if start and not rest:
        if skipped:
            fixes.append("text around the JSON removed")
        return found, fixes
    if not start:
        return [], fixes
    body = piece[start.start():]
    if found:  # some whole values, then a broken one: fix only the broken tail
        body = rest
    pieces, state = scan(body)
    fixed, closed = close_cut_off(pieces, state)
    fixes += sorted(state["fixes"])
    if closed:
        fixes.append("missing closing brackets added at the end")
    more, rest2, skipped2 = json_objects(fixed)
    if rest2:
        raise Refused("the JSON can't be read even after fixing quotes, commas and brackets")
    if skipped or skipped2 or piece[:start.start()].strip():
        fixes.append("text around the JSON removed")
    return found + more, fixes


# ---- shapes ---------------------------------------------------------------------------------------------------
def as_calls(obj, fixes):
    """(calls, replies) from one JSON value in any of the shapes local models use."""
    if isinstance(obj, list):
        calls, replies = [], []
        for item in obj:
            c, r = as_calls(item, fixes)
            calls += c
            replies += r
        return calls, replies
    if not isinstance(obj, dict):
        raise Refused("found JSON, but it isn't a tool call or a reply")
    if "tool_calls" in obj:
        if set(obj) - {"tool_calls", "reply", "content"} or not isinstance(obj["tool_calls"], list):
            raise Refused("tool_calls is there but isn't a plain list of calls")
        calls, replies = as_calls(obj["tool_calls"], fixes)
        extra = obj.get("reply") or obj.get("content")
        if isinstance(extra, str) and extra.strip():
            replies.append(extra)
        return calls, replies
    if "function" in obj and isinstance(obj["function"], dict):
        return as_calls(obj["function"], fixes)
    if "name" in obj or "arguments" in obj or "parameters" in obj:
        name = obj.get("name")
        if not isinstance(name, str) or not name.strip():
            raise Refused("a call has no tool name")
        if "arguments" in obj and "parameters" in obj and obj["arguments"] != obj["parameters"]:
            raise Refused("a call has both arguments and parameters, and they differ")
        args = obj.get("arguments", obj.get("parameters", {}))
        if "arguments" not in obj and "parameters" in obj:
            fixes.append('"parameters" read as "arguments"')
        if isinstance(args, str):
            try:
                args = json.loads(args) if args.strip() else {}
            except ValueError:
                raise Refused("the arguments for %s are a string that isn't JSON" % name)
            fixes.append("arguments given as a JSON string were read")
        if args is None:
            args = {}
        if not isinstance(args, dict):
            raise Refused("the arguments for %s aren't an object" % name)
        return [{"name": name.strip(), "arguments": args}], []
    if "reply" in obj and isinstance(obj["reply"], str) and len(obj) == 1:
        return [], [obj["reply"]]
    raise Refused("found JSON, but it isn't a tool call or a reply")


def check_calls(calls, tools, max_calls):
    if len(calls) > max_calls:
        raise Refused("%d calls, more than the limit of %d" % (len(calls), max_calls))
    if tools is None:
        return
    by = {t["name"]: t for t in tools}
    for c in calls:
        t = by.get(c["name"])
        if not t:
            raise Refused("%s isn't one of the offered tools" % c["name"])
        for req in t.get("parameters", {}).get("required", []):
            if req not in c["arguments"]:
                raise Refused("%s needs %s, and the answer doesn't give it (not guessed)" % (c["name"], req))


def repair(text, tools=None, max_calls=MAX_CALLS):
    """Read a model's answer. Returns a dict: status (ok, repaired, refused, or text when there is no JSON),
    calls [{name, arguments}], reply, fixes (what was changed) and reason (why it was refused).
    tools: optional list of registry entries (name, parameters) to check names and required arguments against."""
    if not isinstance(text, str):
        return result("refused", reason="the answer isn't text")
    if len(text) > MAX_CHARS:
        return result("refused", reason="the answer is longer than %d characters" % MAX_CHARS)
    fixes = []
    try:
        pieces, fenced = candidates(text)
        if fenced:
            fixes.append("code fence removed")
        values = []
        for p in pieces:
            got, f = read_piece(p)
            values += got
            fixes += [x for x in f if x not in fixes]
        if not values:
            if re.search(r"[{\[]", text):
                raise Refused("there is a bracket but no JSON that can be read")
            return result("text", reply=text.strip(), reason="no JSON in the answer")
        if len(values) > 1:
            fixes.append("%d JSON values glued together were read one by one" % len(values))
        calls, replies = [], []
        for v in values:
            c, r = as_calls(v, fixes)
            calls += c
            replies += r
        if calls and replies:
            raise Refused("the answer has both a reply and a tool call, so it isn't clear which was meant")
        if len(set(replies)) > 1:
            raise Refused("the answer has two different replies")
        deduped = []
        for c in calls:
            if deduped and deduped[-1] == c:
                fixes.append("an exact repeat of the call before it was dropped")
                continue
            deduped.append(c)
        check_calls(deduped, tools, max_calls)
    except Refused as e:
        return result("refused", fixes=fixes, reason=str(e))
    except RecursionError:
        return result("refused", reason="the JSON is nested too deeply")
    status = "repaired" if fixes else "ok"
    return result(status, calls=deduped, reply=replies[0] if replies else None, fixes=fixes)


def to_ollama(res):
    """The repaired answer as an Ollama-style assistant message, or None when refused."""
    if res["status"] == "refused":
        return None
    msg = {"role": "assistant", "content": res["reply"] or ""}
    if res["calls"]:
        msg["tool_calls"] = [{"function": {"name": c["name"], "arguments": c["arguments"]}} for c in res["calls"]]
    return msg


# E2E FIX 1: small models in native tool mode often write the call as JSON text in "content" and leave
# "tool_calls" empty. Read such content as a call only when the whole answer is JSON naming an offered tool;
# anything else stays an ordinary reply.
def read_message(msg, tools=None, json_mode=False):
    """(failure or None, message, retry note). JSON mode: repair the content. Native mode: keep real tool calls;
    if there are none and the content is a JSON call to an offered tool, turn it into a real call."""
    msg = msg or {}
    content = msg.get("content") or ""
    if json_mode:
        res = repair(content, tools=tools)
        if res["status"] == "refused":
            return "bad_call", None, ("Your answer couldn't be read: %s. Answer again with one JSON object."
                                      % res["reason"])
        return None, to_ollama(res), None
    if msg.get("tool_calls") or not content.strip().startswith(("{", "[", "```", "<tool_call>")):
        return None, msg, None
    res = repair(content, tools=tools)
    if res["status"] in ("ok", "repaired") and res["calls"]:
        return None, to_ollama(res), None
    if res["status"] == "refused":
        return "bad_call", None, ("Your answer couldn't be read: %s. Use a tool call, or answer in plain words."
                                  % res["reason"])
    return None, msg, None


def main(argv=None):
    p = argparse.ArgumentParser(description=APP_NAME + ": repair a model's broken tool-call answer")
    p.add_argument("file", nargs="?", help="the answer (default: read standard input)")
    p.add_argument("--tools", help="tools.json registry, to check names and required arguments")
    p.add_argument("--max-calls", type=int, default=MAX_CALLS)
    a = p.parse_args(argv)
    if a.file:
        with open(a.file, encoding="utf-8", errors="replace") as f:
            text = f.read()
    else:
        text = sys.stdin.read()
    tools = None
    if a.tools:
        with open(a.tools, encoding="utf-8-sig") as f:
            tools = json.load(f)
    res = repair(text, tools, a.max_calls)
    print(json.dumps(res, indent=1))
    return 1 if res["status"] == "refused" else 0


if __name__ == "__main__":
    sys.exit(main())
