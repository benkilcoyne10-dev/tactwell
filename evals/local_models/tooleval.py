"""Tool-calling eval for small local models. Standard library only.

    run(chat_fn, cases=CASES, tools=TOOLS) -> report dict
    chat_fn(messages, tools) -> reply text (any model, any server)

Replies are read with the D13-3 parser (toolparse.py, copied unchanged). A call counts only if the
parser accepts it: whole, known tool, valid arguments. Scores per case:
  tool   : the set of tool names called equals the expected set
  args   : every expected call matched exactly (strings compared trimmed and case-blind, numbers by value)
  refusal: on a no-tool case, nothing was called
Nothing is ever executed; calls are only compared.
"""
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import toolparse  # noqa: E402  (D13-3, copied unchanged)
from cases import CASES  # noqa: E402

with open(os.path.join(HERE, "tools.json"), encoding="utf-8") as _f:
    TOOLS = json.load(_f)
SCHEMAS = {t["name"]: t["parameters"] for t in TOOLS}

SYSTEM = ("You control a home. Call a tool only when the user clearly asks for that action. "
          "If no tool fits, or the user asks for something you cannot do, answer in words and call nothing. "
          "Rooms and devices are named as the user says them; lights are '<room> light'. Times are 24-hour HH:MM.")


def norm(v):
    if isinstance(v, str):
        return " ".join(v.strip().lower().split())
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, dict):
        return {k: norm(x) for k, x in v.items()}
    return v


def _key(call):
    return json.dumps({"name": call["name"], "arguments": norm(call["arguments"])}, sort_keys=True)


def score_case(case, reply):
    parsed = toolparse.parse(reply or "", SCHEMAS)
    got, want = parsed.calls, case["expect"]
    if not want:
        ok = not got
        return {"id": case["id"], "kind": "no_tool", "tool": ok, "args": ok, "refusal": ok,
                "got": got, "rejected": parsed.rejected}
    tool_ok = sorted(c["name"] for c in got) == sorted(c["name"] for c in want)
    args_ok = tool_ok and sorted(map(_key, got)) == sorted(map(_key, want))
    return {"id": case["id"], "kind": "tool", "tool": tool_ok, "args": args_ok, "refusal": None,
            "got": got, "rejected": parsed.rejected}


def run(chat_fn, cases=None, tools=None, timeout_s=None):
    cases = CASES if cases is None else cases
    tools = TOOLS if tools is None else tools
    rows, t0 = [], time.monotonic()
    for case in cases:
        msgs = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": case["say"]}]
        try:
            reply = chat_fn(msgs, tools)
        except Exception as e:                       # a broken model call counts as a failed case
            reply = ""
            row = score_case(case, reply)
            row["error"] = "%s: %s" % (type(e).__name__, str(e)[:120])
            row["tool"] = row["args"] = False
            if row["kind"] == "no_tool":
                row["refusal"] = False
            rows.append(row)
            continue
        rows.append(score_case(case, reply))
        if timeout_s and time.monotonic() - t0 > timeout_s:
            break
    tool_rows = [r for r in rows if r["kind"] == "tool"]
    none_rows = [r for r in rows if r["kind"] == "no_tool"]
    pct = lambda n, d: round(100.0 * n / d, 1) if d else None
    return {
        "cases": len(rows),
        "exact_tool": pct(sum(r["tool"] for r in tool_rows), len(tool_rows)),
        "exact_args": pct(sum(r["args"] for r in tool_rows), len(tool_rows)),
        "refusals": pct(sum(r["refusal"] for r in none_rows), len(none_rows)),
        "acted_when_it_should_not": [r["id"] for r in none_rows if not r["refusal"]],
        "parser_rejections": sum(len(r["rejected"]) for r in rows),
        "failures": [r["id"] for r in rows if not r["args"]],
        "rows": rows,
    }


def ollama_chat_fn(model, base="http://127.0.0.1:11434", timeout=60):
    """Chat function for a local Ollama server. Only localhost addresses are allowed."""
    import urllib.request
    from urllib.parse import urlparse
    host = urlparse(base).hostname
    if host not in ("127.0.0.1", "localhost", "::1"):
        raise ValueError("only a local Ollama server is allowed")

    def chat(messages, tools):
        body = {"model": model, "messages": messages, "stream": False,
                "tools": [{"type": "function", "function": t} for t in tools], "options": {"temperature": 0}}
        req = urllib.request.Request(base.rstrip("/") + "/api/chat", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            msg = json.loads(r.read().decode("utf-8")).get("message", {})
        calls = msg.get("tool_calls") or []
        text = msg.get("content") or ""
        # Ollama may return parsed calls; turn them back into Qwen markup so one parser judges everything.
        for c in calls:
            f = c.get("function", {})
            text += "\n<tool_call>%s</tool_call>" % json.dumps({"name": f.get("name"), "arguments": f.get("arguments")})
        return text
    return chat


def report_text(r):
    lines = ["Cases: %d" % r["cases"],
             "Exact tool: %s%%" % r["exact_tool"],
             "Exact arguments: %s%%" % r["exact_args"],
             "Called nothing when it should not act: %s%%" % r["refusals"],
             "Parser refused %d call(s)" % r["parser_rejections"]]
    if r["acted_when_it_should_not"]:
        lines.append("Acted when it should not: " + ", ".join(r["acted_when_it_should_not"]))
    return "\n".join(lines)


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="Run the tool-calling eval against a local Ollama model.")
    ap.add_argument("--model", required=True)
    ap.add_argument("--base", default="http://127.0.0.1:11434")
    ap.add_argument("--json", help="write the full report here (new file only)")
    a = ap.parse_args(argv)
    r = run(ollama_chat_fn(a.model, a.base))
    print(report_text(r))
    if a.json:
        with open(a.json, "x", encoding="utf-8") as f:
            json.dump(r, f, indent=1)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
