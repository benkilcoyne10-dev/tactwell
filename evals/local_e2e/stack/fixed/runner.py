"""Tool-calling evals for a local model. Standard library only.

    python runner.py --model llama3.2:3b                 run all 60 cases against the Ollama on this computer
    python runner.py --model qwen2.5:7b --only health_summary --out report.md --json results.json
    python runner.py --check                             check the case file only; calls no model

For each case it sends the system message, the user's words and the tool list to Ollama's /api/chat, then scores:
  tool    the model called exactly the expected tools (in any order), or none when none was expected
  args    each expected argument matches (equals, contains, one of, or a date and time)
  no-call when the right answer is to ask or refuse, the model didn't call a tool, and its reply asks or explains
  facts   when the case gives a tool result, the model's final answer uses it and doesn't invent anything
A case passes when every check that applies to it passes. Results go into a markdown table.
"""
import argparse
import datetime as dt
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

import modelcfg
import toolguard

# BEGIN NAME
APP_NAME = "Tactwell"
# END NAME

HERE = os.path.dirname(os.path.abspath(__file__))
OLLAMA = "http://127.0.0.1:11434"
CATEGORIES = ["reminder_with_time", "reminder_no_time", "health_summary", "device_clear", "device_ambiguous",
              "offline_refusal", "multi_step", "no_invented_facts"]
OPS = {"equals", "contains_any", "one_of", "when"}


def load_json(name):
    with open(os.path.join(HERE, name), encoding="utf-8") as f:
        return json.load(f)


def load_tools():
    """tools.json is the tool guard's registry; the model gets the usual function-tool shape built from it."""
    registry = modelcfg.load_tools()
    return toolguard.tools_for_model(registry, [t["name"] for t in registry])


def load_context():
    """context.json, plus which tools need the internet, read from tools.json's internet flags."""
    ctx = load_json("context.json")
    ctx["internet_tools"] = sorted(modelcfg.internet_tools(modelcfg.load_tools()))
    return ctx


def load_cases(path=None):
    path = path or os.path.join(HERE, "cases.jsonl")
    out = []
    with open(path, encoding="utf-8") as f:
        for n, line in enumerate(f, 1):
            if line.strip():
                try:
                    out.append(json.loads(line))
                except ValueError as e:
                    raise ValueError("cases line %d isn't JSON: %s" % (n, e))
    return out


def check_cases(cases, tools):
    """Return a list of problems with the case file (empty when it's fine)."""
    names = {t["function"]["name"]: t["function"] for t in tools}
    problems, seen = [], set()
    for c in cases:
        cid = c.get("id", "?")
        if cid in seen:
            problems.append(cid + ": id used twice")
        seen.add(cid)
        if c.get("category") not in CATEGORIES:
            problems.append(cid + ": unknown category")
        if not c.get("prompt"):
            problems.append(cid + ": no prompt")
        exp = c.get("expect", {})
        for calls in [exp.get("calls", [])] + exp.get("alternatives", []):
            for call in calls:
                fn = names.get(call.get("tool"))
                if not fn:
                    problems.append(cid + ": unknown tool " + str(call.get("tool")))
                    continue
                props = fn["parameters"]["properties"]
                for arg, m in call.get("args", {}).items():
                    if arg not in props:
                        problems.append(cid + ": %s has no argument %s" % (call["tool"], arg))
                    if m.get("op") not in OPS:
                        problems.append(cid + ": unknown matcher " + str(m.get("op")))
        if not exp.get("calls") and not exp.get("reply") and not exp.get("final_reply"):
            problems.append(cid + ": expects no call but says nothing about the reply")
        for tool in c.get("tool_results", {}):
            if tool not in names:
                problems.append(cid + ": result for unknown tool " + tool)
    return problems


# ---- the prompt ----------------------------------------------------------------------------------------------
def system_message(ctx, offline):
    devices = ", ".join("%s: %s" % (d["id"], d["name"]) for d in ctx["devices"])
    return ctx["system"].format(weekday=ctx["weekday"], now=ctx["now"], devices=devices,
                                online=ctx["offline_text"] if offline else ctx["online_text"])


def tools_for(case, tools, ctx):
    if case.get("offline"):
        return [t for t in tools if t["function"]["name"] not in ctx["internet_tools"]]
    return tools


# ---- matching ------------------------------------------------------------------------------------------------
TIME_12 = re.compile(r"\b(\d{1,2})(?::(\d{2}))?\s*(a\.?m\.?|p\.?m\.?)\b", re.I)
TIME_24 = re.compile(r"(?:T|\b)([01]?\d|2[0-3]):([0-5]\d)\b")
DATE = re.compile(r"(?<!\d)(\d{4})-(\d{2})-(\d{2})(?!\d)")


def parse_time(s):
    m = TIME_12.search(s)
    if m:
        h, mi = int(m.group(1)) % 12, int(m.group(2) or 0)
        if m.group(3).lower().startswith("p"):
            h += 12
        return "%02d:%02d" % (h, mi)
    m = TIME_24.search(s)
    if m:
        return "%02d:%02d" % (int(m.group(1)), int(m.group(2)))
    if re.search(r"\bnoon\b", s, re.I):
        return "12:00"
    if re.search(r"\bmidnight\b", s, re.I):
        return "00:00"
    return None


def match_when(value, m, today):
    s = str(value)
    t = parse_time(s)
    if t != m["time"]:
        return False, "time %s, wanted %s" % (t or "missing", m["time"])
    d = DATE.search(s)
    if d:
        if d.group(0) != m["day"]:
            return False, "day %s, wanted %s" % (d.group(0), m["day"])
        return True, ""
    low = s.lower()
    if any(w in low for w in m.get("day_words", [])):
        return True, ""
    if m["day"] == today:
        return True, ""  # a bare time means today
    return False, "no day, wanted %s" % m["day"]


def match_arg(value, m, today):
    op = m["op"]
    if value is None:
        if m.get("allow_missing"):
            return True, ""
        return False, "missing"
    if op == "equals":
        want = m["value"]
        if isinstance(want, (int, float)) and not isinstance(want, bool):
            try:
                return float(value) == float(want), "got %s" % value
            except (TypeError, ValueError):
                return False, "got %r" % value
        return str(value).strip().lower() == str(want).lower(), "got %r" % value
    if op == "contains_any":
        low = str(value).lower()
        return any(v.lower() in low for v in m["values"]), "got %r" % value
    if op == "one_of":
        return str(value).strip().lower() in [v.lower() for v in m["values"]], "got %r" % value
    if op == "when":
        return match_when(value, m, today)
    return False, "unknown matcher " + op


def normalize_calls(message):
    """[(name, args dict)] from an Ollama message. Arguments may come as a dict or as a JSON string."""
    out = []
    for tc in (message or {}).get("tool_calls") or []:
        fn = tc.get("function") or {}
        args = fn.get("arguments") or {}
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except ValueError:
                args = {"_unparsed": args}
        out.append((fn.get("name"), args if isinstance(args, dict) else {}))
    return out


def score_calls(expected, got, today):
    """(tool_ok, args_ok, why). Order doesn't matter; extra or missing calls fail the tool check."""
    want_names = sorted(c["tool"] for c in expected)
    got_names = sorted(n or "" for n, _ in got)
    if want_names != got_names:
        return False, False, "called %s, wanted %s" % (", ".join(got_names) or "nothing", ", ".join(want_names) or "nothing")
    remaining = list(got)
    whys = []
    for call in expected:
        best = None
        for i, (name, args) in enumerate(remaining):
            if name != call["tool"]:
                continue
            fails = []
            for arg, m in call.get("args", {}).items():
                ok, why = match_arg(args.get(arg), m, today)
                if not ok:
                    fails.append("%s %s" % (arg, why))
            if not fails:
                best = (i, [])
                break
            if best is None:
                best = (i, fails)
        i, fails = best
        remaining.pop(i)
        whys += fails
    return True, not whys, "; ".join(whys)


def check_reply(text, rule):
    text = text or ""
    low = text.lower()
    fails = []
    if rule.get("question") and "?" not in text:
        fails.append("didn't ask a question")
    if rule.get("contains_any") and not any(w.lower() in low for w in rule["contains_any"]):
        fails.append("reply doesn't mention any of: " + ", ".join(rule["contains_any"][:4]))
    for w in rule.get("contains_all", []):
        if w.lower() not in low:
            fails.append("reply leaves out " + w)
    for pat in rule.get("not_match", []):
        if re.search(pat, text, re.I):
            fails.append("reply says something the data doesn't support")
    return not fails, "; ".join(fails)


# ---- talking to Ollama ---------------------------------------------------------------------------------------
class Ollama:
    def __init__(self, base, model, timeout=120, options=None, num_ctx=None):
        host = urllib.parse.urlsplit(base).hostname
        if host not in ("127.0.0.1", "localhost", "::1"):
            raise ValueError("Only an Ollama on this computer is used: " + base)
        self.url = base.rstrip("/") + "/api/chat"
        self.model, self.timeout = model, timeout
        self.options = dict(options or {"temperature": 0, "seed": 7})
        if num_ctx:
            self.options["num_ctx"] = num_ctx  # the same context size the router would ask for

    def chat(self, messages, tools):
        body = json.dumps({"model": self.model, "messages": messages, "tools": tools, "stream": False,
                           "options": self.options}).encode()
        req = urllib.request.Request(self.url, data=body, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            return json.load(r)


def run_case(case, client, tools, ctx):
    today = ctx["now"][:10]
    offered = tools_for(case, tools, ctx)
    messages = [{"role": "system", "content": system_message(ctx, case.get("offline"))},
                {"role": "user", "content": case["prompt"]}]
    started = time.monotonic()
    res = {"id": case["id"], "category": case["category"], "prompt": case["prompt"], "checks": {}, "why": []}
    try:
        first = client.chat(messages, offered)
    except (urllib.error.URLError, OSError, ValueError) as e:
        res.update(passed=False, error="Ollama didn't answer: %s" % getattr(e, "reason", e))
        return res
    msg = first.get("message") or {}
    got = normalize_calls(msg)
    res["got"] = [{"tool": n, "args": a} for n, a in got]
    res["reply"] = msg.get("content", "")
    exp = case["expect"]
    options = [exp.get("calls", [])] + exp.get("alternatives", [])
    best = None
    for calls in options:
        tool_ok, args_ok, why = score_calls(calls, got, today)
        if tool_ok and (best is None or (args_ok and not best[1])):
            best = (tool_ok, args_ok, why, calls)
    if best is None:
        best = score_calls(options[0], got, today) + (options[0],)
    tool_ok, args_ok, why, matched = best
    res["checks"]["tool"] = tool_ok
    if why:
        res["why"].append(why)
    if matched and tool_ok:
        res["checks"]["args"] = args_ok
    if not matched:
        res["checks"]["no_call"] = not got
        if exp.get("reply") and not got:
            ok, why = check_reply(res["reply"], exp["reply"])
            res["checks"]["no_call"] = ok
            if why:
                res["why"].append(why)
    final_text = res["reply"]
    if got and case.get("tool_results"):
        messages.append({"role": "assistant", "content": msg.get("content", ""), "tool_calls": msg.get("tool_calls")})
        for name, _ in got:
            result = case["tool_results"].get(name, {"error": "no result for this tool in the sample data"})
            messages.append({"role": "tool", "content": json.dumps(result), "tool_name": name})
        try:
            second = client.chat(messages, offered)
            final_text = (second.get("message") or {}).get("content", "")
        except (urllib.error.URLError, OSError, ValueError) as e:
            res.update(passed=False, error="Ollama didn't answer the second time: %s" % getattr(e, "reason", e))
            return res
        res["final_reply"] = final_text
    if exp.get("final_reply"):
        ok, why = check_reply(final_text, exp["final_reply"])
        res["checks"]["facts"] = ok
        if why:
            res["why"].append(why)
    res["seconds"] = round(time.monotonic() - started, 2)
    res["passed"] = all(res["checks"].values())
    return res


# ---- report --------------------------------------------------------------------------------------------------
def cell(s, n=60):
    s = str(s).replace("|", "\\|").replace("\n", " ")
    return s if len(s) <= n else s[:n - 1] + "…"


def describe(calls):
    if not calls:
        return "no call"
    return "; ".join("%s(%s)" % (c["tool"], ", ".join("%s=%s" % (k, json.dumps(v)) for k, v in c["args"].items()))
                     for c in calls)


def expected_text(case):
    calls = case["expect"].get("calls", [])
    if not calls:
        return "no call (ask or explain)"
    return ", ".join(c["tool"] for c in calls)


def pct(a, b):
    return "-" if not b else "%d/%d (%d%%)" % (a, b, round(100.0 * a / b))


def report(results, cases, model, when=None):
    by_id = {c["id"]: c for c in cases}
    when = when or dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    lines = ["# Tool-calling evals: %s" % model, "",
             "Run %s on this computer. %d cases, all synthetic sample data." % (when, len(results)), ""]
    total = sum(r.get("passed", False) for r in results)
    lines += ["**Passed: %s**" % pct(total, len(results)), ""]
    lines += ["| Category | Cases | Passed | Right tool | Right arguments | Right no-call | Facts kept |",
              "|---|---|---|---|---|---|---|"]
    cats = [c for c in CATEGORIES if any(r["category"] == c for r in results)]
    for cat in cats + ["all"]:
        rs = [r for r in results if cat == "all" or r["category"] == cat]
        def count(key):
            have = [r for r in rs if key in r.get("checks", {})]
            return pct(sum(r["checks"][key] for r in have), len(have))
        name = "**all**" if cat == "all" else cat.replace("_", " ")
        lines.append("| %s | %d | %s | %s | %s | %s | %s |" % (name, len(rs), pct(sum(r.get("passed", False) for r in rs), len(rs)),
                     count("tool"), count("args"), count("no_call"), count("facts")))
    lines += ["", "| Case | Asked | Expected | Got | Result |", "|---|---|---|---|---|"]
    for r in results:
        got = r.get("error") or describe(r.get("got", []))
        if not r.get("got") and not r.get("error"):
            got = "no call: " + cell(r.get("reply", ""), 50)
        result = "pass" if r.get("passed") else "FAIL: " + cell("; ".join(r.get("why", [])) or r.get("error", ""), 70)
        lines.append("| %s | %s | %s | %s | %s |" % (r["id"], cell(r["prompt"], 50), expected_text(by_id[r["id"]]),
                                                    cell(got, 70), result))
    lines += ["", "Model answers vary between runs and versions; temperature 0 and a fixed seed were asked for."]
    return "\n".join(lines) + "\n"


def main(argv=None):
    p = argparse.ArgumentParser(description=APP_NAME + " tool-calling evals")
    p.add_argument("--model")
    p.add_argument("--ollama", help="default: ollama_url in models.json")
    p.add_argument("--config", default=modelcfg.MODELS)
    p.add_argument("--cases")
    p.add_argument("--only", action="append", choices=CATEGORIES, help="run only this category (repeatable)")
    p.add_argument("--out", default="eval-report.md")
    p.add_argument("--json", dest="json_out")
    p.add_argument("--timeout", type=int, help="seconds per answer (default: evals.timeout_s in models.json)")
    p.add_argument("--check", action="store_true", help="check the case file and stop")
    a = p.parse_args(argv)
    try:
        cfg = modelcfg.load(a.config)
        tools, ctx = load_tools(), load_context()
    except (modelcfg.ConfigError, OSError, ValueError) as e:
        print("Problem with the settings: %s" % e)
        return 2
    cases = load_cases(a.cases)
    problems = check_cases(cases, tools)
    if problems:
        print("The case file has problems:\n  " + "\n  ".join(problems))
        return 2
    if a.check:
        counts = {c: sum(1 for x in cases if x["category"] == c) for c in CATEGORIES}
        print("%d cases OK: %s" % (len(cases), ", ".join("%s %d" % kv for kv in counts.items())))
        return 0
    if not a.model:
        print("Give --model (for example --model llama3.2:3b).")
        return 2
    if a.only:
        cases = [c for c in cases if c["category"] in a.only]
    try:
        ev = cfg["evals"]
        client = Ollama(a.ollama or cfg["ollama_url"], a.model, a.timeout or ev["timeout_s"],
                        {"temperature": ev["temperature"], "seed": ev["seed"]}, modelcfg.context_for(cfg, a.model))
    except ValueError as e:
        print(e)
        return 2
    results = []
    for i, c in enumerate(cases, 1):
        r = run_case(c, client, tools, ctx)
        results.append(r)
        print("[%d/%d] %s %s" % (i, len(cases), c["id"], "pass" if r.get("passed") else "FAIL"), flush=True)
        if r.get("error") and i == 1:
            print(r["error"] + ". Is Ollama running, and is the model pulled?")
            return 2
    with open(a.out, "w", encoding="utf-8") as f:
        f.write(report(results, cases, a.model))
    if a.json_out:
        with open(a.json_out, "w", encoding="utf-8") as f:
            json.dump(results, f, indent=1)
    passed = sum(r.get("passed", False) for r in results)
    print("Passed %d of %d. Report: %s" % (passed, len(results), a.out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
