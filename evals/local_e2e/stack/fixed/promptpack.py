"""Prompt pack for small local models: one system prompt, short tool notes and worked examples per model size.
Standard library only.

    python promptpack.py --check                       check all three classes (examples valid, sizes, no overlap with evals)
    python promptpack.py --model llama3.2:3b --show    print the messages a turn would send

Classes (prompts/class-*.json):
  3-4b   JSON mode: tools are listed in the system prompt and the model answers with one JSON object.
         Worked examples go in as earlier user and assistant turns.
  7-9b   Ollama's own tool calling with short tool descriptions; examples written into the system prompt.
  20b+   Ollama's own tool calling with the full descriptions and only the harder examples.
"""
import argparse
import datetime as dt
import json
import os
import re
import sys

import toolguard

# BEGIN NAME
APP_NAME = "Tactwell"
# END NAME

HERE = os.path.dirname(os.path.abspath(__file__))
PROMPTS = os.path.join(HERE, "prompts")
CLASSES = ("3-4b", "7-9b", "20b+")
CHARS_PER_TOKEN = 4


class PackError(ValueError):
    pass


def load_class(name):
    path = os.path.join(PROMPTS, "class-%s.json" % name.replace("+", "plus"))
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def class_for_model(tag):
    """The class for a model tag such as llama3.2:3b or qwen2.5:14b. Unknown sizes get the most guided class."""
    m = re.search(r"(?<![\d.])(\d+(?:\.\d+)?)\s*b\b", (tag or "").lower().split(":")[-1]) or \
        re.search(r"(?<![\d.])(\d+(?:\.\d+)?)b\b", (tag or "").lower())
    if not m:
        return "3-4b"
    size = float(m.group(1))
    if size < 5:
        return "3-4b"
    if size < 20:
        return "7-9b"
    return "20b+"


# ---- filling in the prompt ------------------------------------------------------------------------------------
def days(ctx):
    now = dt.datetime.fromisoformat(ctx["now"])
    return {"today": now.date().isoformat(), "tomorrow": (now + dt.timedelta(days=1)).date().isoformat(),
            "tomorrow_word": "tomorrow"}


def fill(value, ctx):
    """Put today's and tomorrow's dates into an example (strings, lists and dicts)."""
    d = days(ctx)
    if isinstance(value, str):
        for k, v in d.items():
            value = value.replace("{" + k + "}", v)
        return value
    if isinstance(value, list):
        return [fill(v, ctx) for v in value]
    if isinstance(value, dict):
        return {k: fill(v, ctx) for k, v in value.items()}
    return value


def usable_examples(cls, offline):
    out = []
    for ex in cls["examples"]:
        if offline and ex.get("online_only") or not offline and ex.get("offline_only"):
            continue
        out.append(ex)
    return out


def describe(tool, cls):
    """The tool's description for this class: the short note if the class has one, otherwise the registry's."""
    return cls.get("tool_notes", {}).get(tool["name"]) or tool.get("description", "")


def tool_line(tool, cls):
    props = tool.get("parameters", {}).get("properties", {})
    req = set(tool.get("parameters", {}).get("required", []))
    args = []
    for k, p in props.items():
        kind = "|".join(p["enum"]) if "enum" in p else p.get("type", "any")
        args.append("%s%s: %s" % (k, "" if k in req else "?", kind))
    return "- %s(%s): %s" % (tool["name"], ", ".join(args), describe(tool, cls))


def example_line(ex):
    if "calls" in ex:
        calls = "; ".join("%s(%s)" % (c["name"], ", ".join("%s=%s" % (k, json.dumps(v))
                                                         for k, v in c["arguments"].items())) for c in ex["calls"])
        return 'User: "%s" -> call %s' % (ex["user"], calls)
    return 'User: "%s" -> no tool, say: "%s"' % (ex["user"], ex["reply"])


def json_reply(ex):
    if "calls" in ex:
        return json.dumps({"tool_calls": [{"name": c["name"], "arguments": c["arguments"]} for c in ex["calls"]]})
    return json.dumps({"reply": ex["reply"]})


def registry_for(registry, names):
    by = {t["name"]: t for t in registry}
    return [by[n] for n in names if n in by]


def model_tools(cls, tools):
    """What goes in the request's tools field: nothing in JSON mode, otherwise the class's descriptions."""
    if cls["mode"] == "json":
        return []
    return [{"type": "function", "function": {"name": t["name"], "description": describe(t, cls),
                                              "parameters": t.get("parameters", {"type": "object"})}}
            for t in tools]


def build_messages(cls, ctx, tools, user_text, offline=False):
    """The messages for one turn. tools are registry entries (name, description, parameters)."""
    names = {t["name"] for t in tools}
    exs = [ex for ex in usable_examples(cls, offline)
           if all(c["name"] in names for c in ex.get("calls", []))]
    exs = fill(exs, ctx)
    devices = ", ".join("%s: %s" % (d["id"], d["name"]) for d in ctx["devices"])
    fields = {"weekday": ctx["weekday"], "now": ctx["now"], "devices": devices,
              "online": ctx["offline_text"] if offline else ctx["online_text"],
              "tool_lines": "\n".join(tool_line(t, cls) for t in tools),
              "example_lines": "\n".join(example_line(ex) for ex in exs)}
    messages = [{"role": "system", "content": cls["system"].format(**fields)}]
    if cls["mode"] == "json":
        for ex in exs:
            messages.append({"role": "user", "content": ex["user"]})
            messages.append({"role": "assistant", "content": json_reply(ex)})
    messages.append({"role": "user", "content": user_text})
    return messages


# ---- reading the reply ----------------------------------------------------------------------------------------
FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.S)


def first_json_object(text):
    """The first complete JSON object in the text, or None. Skips prose and code fences around it."""
    text = text or ""
    m = FENCE.search(text)
    if m:
        text = m.group(1)
    dec = json.JSONDecoder()
    for i, ch in enumerate(text):
        if ch == "{":
            try:
                obj, _ = dec.raw_decode(text, i)
            except ValueError:
                continue
            if isinstance(obj, dict):
                return obj
    return None


def to_message(cls, message):
    """An Ollama-shaped message with tool_calls, whatever mode the class uses. JSON mode replies are read here;
    a reply that isn't the agreed JSON is kept as plain text (so it scores as no tool call)."""
    if cls["mode"] != "json":
        return message
    obj = first_json_object(message.get("content", ""))
    if obj is None:
        return {"role": "assistant", "content": message.get("content", "")}
    if isinstance(obj.get("tool_calls"), list):
        calls = [{"function": {"name": c.get("name"), "arguments": c.get("arguments") or {}}}
                 for c in obj["tool_calls"] if isinstance(c, dict)]
        return {"role": "assistant", "content": "", "tool_calls": calls}
    if isinstance(obj.get("reply"), str):
        return {"role": "assistant", "content": obj["reply"]}
    return {"role": "assistant", "content": message.get("content", "")}


def follow_up(cls, messages, assistant_msg, results):
    """Messages for the turn after tool results came back."""
    if cls["mode"] != "json":
        out = messages + [{"role": "assistant", "content": assistant_msg.get("content", ""),
                           "tool_calls": assistant_msg.get("tool_calls")}]
        for name, result in results:
            out.append({"role": "tool", "content": json.dumps(result), "tool_name": name})
        return out
    calls = [{"name": tc["function"]["name"], "arguments": tc["function"]["arguments"]}
             for tc in assistant_msg.get("tool_calls") or []]
    text = cls["after_tools"].format(results=json.dumps({n: r for n, r in results}))
    return messages + [{"role": "assistant", "content": json.dumps({"tool_calls": calls})},
                       {"role": "user", "content": text}]


# ---- checks ---------------------------------------------------------------------------------------------------
def estimate_tokens(messages, tools):
    return (len(json.dumps(messages)) + len(json.dumps(tools)) + CHARS_PER_TOKEN - 1) // CHARS_PER_TOKEN


def words(text):
    return set(re.findall(r"[a-z0-9']+", text.lower()))


def overlap(a, b):
    wa, wb = words(a), words(b)
    return len(wa & wb) / max(1, len(wa | wb))


def check_class(cls, registry, ctx, cases, smallest_context):
    problems = []
    by = {t["name"]: t for t in registry}
    for name, note in cls.get("tool_notes", {}).items():
        if name not in by:
            problems.append("note for an unknown tool %s" % name)
        if len(note.split()) > cls["description_words"]:
            problems.append("the note for %s is longer than %d words" % (name, cls["description_words"]))
    for ex in cls["examples"]:
        if not ("calls" in ex) ^ ("reply" in ex):
            problems.append("example %r needs calls or reply, not both" % ex["user"])
        for c in fill(ex.get("calls", []), ctx):
            if c["name"] not in by:
                problems.append("example %r calls an unknown tool %s" % (ex["user"], c["name"]))
                continue
            errs = toolguard.validate_args(by[c["name"]].get("parameters", {"type": "object"}), c["arguments"])
            if errs:
                problems.append("example %r: %s" % (ex["user"], errs[0]))
        for case in cases:
            if overlap(ex["user"], case["prompt"]) >= 0.6:
                problems.append("example %r is too close to the eval case %s" % (ex["user"], case["id"]))
    if cls["class"] != "20b+":
        shown = {c["name"] for ex in cls["examples"] for c in ex.get("calls", [])}
        missing = sorted(set(by) - shown - {"web_search"})
        if missing:
            problems.append("no worked example for %s" % ", ".join(missing))
        if not any("reply" in ex and ex["reply"].rstrip().endswith("?") for ex in cls["examples"]):
            problems.append("no ask-back example")
        if not any("reply" in ex and not ex["reply"].rstrip().endswith("?") for ex in cls["examples"]):
            problems.append("no no-tool example")
    for offline in (False, True):
        msgs = build_messages(cls, ctx, registry, "x", offline)
        size = estimate_tokens(msgs, model_tools(cls, registry))
        budget = int(smallest_context * cls["context_share"])
        if size > budget:
            problems.append("the prompt is about %d tokens, over the budget of %d" % (size, budget))
    return problems


def smallest_context(models_cfg, name):
    sizes = [t[r]["context"] for t in models_cfg["tiers"] for r in ("small", "large")
             if class_for_model(t[r]["tag"]) == name]
    return min(sizes) if sizes else 8192


def main(argv=None):
    import modelcfg
    import runner
    p = argparse.ArgumentParser(description=APP_NAME + " prompt pack")
    p.add_argument("--check", action="store_true")
    p.add_argument("--model", default="llama3.2:3b")
    p.add_argument("--show", action="store_true")
    p.add_argument("--offline", action="store_true")
    p.add_argument("--text", default="Turn on the porch light")
    a = p.parse_args(argv)
    registry, ctx, cfg = modelcfg.load_tools(), runner.load_context(), modelcfg.load()
    if a.check:
        bad = 0
        for name in CLASSES:
            cls = load_class(name)
            probs = check_class(cls, registry, ctx, runner.load_cases(), smallest_context(cfg, name))
            size = estimate_tokens(build_messages(cls, ctx, registry, "x"), model_tools(cls, registry))
            print("%-5s %-6s about %4d tokens  %s" % (name, cls["mode"], size, "OK" if not probs else
                                                     "; ".join(probs)))
            bad += len(probs)
        return 1 if bad else 0
    cls = load_class(class_for_model(a.model))
    print(json.dumps({"class": cls["class"], "messages": build_messages(cls, ctx, registry, a.text, a.offline),
                      "tools": model_tools(cls, registry)}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
