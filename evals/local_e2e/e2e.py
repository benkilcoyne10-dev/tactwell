"""D12-3: the local stack end to end, against a fake Ollama that makes small-model mistakes.

Each D10-9 eval case goes through, in order:
  D10-8 router      picks the model for the computer's memory tier
  D11-4 prompts     builds the messages for that model's class (JSON mode or Ollama tool calling)
  fake Ollama       answers, sometimes with a fault (fakeollama.py)
  D11-5 repair      reads JSON-mode answers (and, in the fixed stack, tool calls written as text)
  D11-4 tool guard  checks tool names and arguments; a bad call gets the guard's retry note
  D11-6 fallback    after a failure: retry, a smaller job or model, or ask the user (cloud stays off)
  D10-9 scoring     right tool and arguments, or the right question back, and no invented facts

    python e2e.py                 orig and fixed stacks, all tiers, table to stdout
    python e2e.py --stack orig    one stack
    python e2e.py --json out.json

Outcomes per case: pass; asked (nothing was done and the user was asked to say it again: safe, but not a
pass); wrong_action (a tool ran that shouldn't have, or with wrong arguments); wrong_reply (no tool ran but
the answer was wrong, or it made up a fact). Standard library only, no network.
"""
import argparse
import collections
import importlib
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import fakeollama  # noqa: E402

MODULES = ("toolguard", "modelcfg", "router", "promptpack", "runner", "json_repair", "fallback")
TIERS = (8, 16, 32, 64, 128)
MAX_ATTEMPTS = 6


class Stack:
    """One copy of the stack (stack/orig or stack/fixed). Use it inside `with`, so names the modules import
    later (some import inside functions) find this copy and not the other one."""

    def __init__(self, which):
        self.which = which
        self.dir = os.path.join(HERE, "stack", which)
        self.mods = {}
        with self:
            for m in MODULES:
                self.mods[m] = importlib.import_module(m)
                setattr(self, m, self.mods[m])
            self.ctx = self.runner.load_context()
            self.registry = self.modelcfg.load_tools()
            self.tools = self.runner.load_tools()
            self.cfg = self.router.load_config(os.path.join(self.dir, "models.json"))
            self.cases = self.runner.load_cases(os.path.join(self.dir, "cases.jsonl"))
        self.installed = sorted({t[k]["tag"] for t in self.cfg["tiers"] for k in ("small", "large")})

    def __enter__(self):
        self._path = list(sys.path)
        for m in MODULES:
            sys.modules.pop(m, None)
        sys.modules.update(self.mods)
        sys.path.insert(0, self.dir)
        return self

    def __exit__(self, *exc):
        for m in MODULES:
            sys.modules.pop(m, None)
        sys.path[:] = self._path
        return False


# ---- reading one answer ---------------------------------------------------------------------------------------
def read_as_shipped(st, cls, msg, tools):
    """The wiring the D11-4 and D11-5 READMEs describe: JSON-mode answers go through the repair; Ollama tool
    calls go straight to the guard. Returns (failure or None, message, note)."""
    if cls["mode"] == "json":
        res = st.json_repair.repair(msg.get("content", ""), tools=tools)
        if res["status"] == "refused":
            return "bad_call", None, "Your answer couldn't be read: %s. Answer again with one JSON object." % res["reason"]
        return None, st.json_repair.to_ollama(res), None
    return None, msg, None


def read_answer(st, cls, msg, tools):
    hook = getattr(st.json_repair, "read_message", None)              # only the fixed stack has it (E2E FIX 1)
    if hook:
        return hook(msg, tools, cls["mode"] == "json")
    return read_as_shipped(st, cls, msg, tools)


def guard(st, msg, tools, user_text):
    """(calls, note): calls [(name, args)] that passed the guard, or a retry note for the first bad one."""
    by = {t["name"]: t for t in tools}
    calls = []
    for tc in st.toolguard.parse_tool_calls(msg, offered=list(by)):
        if tc.error:
            return None, tc.error + " Call one of: %s, or answer without a tool." % ", ".join(by)
        args = tc.arguments
        errors = st.toolguard.validate_args(by[tc.name]["parameters"], args)
        if errors:
            return None, st.toolguard.retry_message(tc.name, errors, by[tc.name]["parameters"])
        ground = getattr(st.toolguard, "grounded", None)               # only the fixed stack has it (E2E FIX 4)
        problem = ground(tc.name, args, user_text, st.ctx) if ground else None
        if problem:
            return None, problem
        calls.append((tc.name, args))
    return calls, None


# ---- one case -------------------------------------------------------------------------------------------------
def run_case(st, fake, case, ram):
    ctx = st.ctx
    offline = bool(case.get("offline"))
    offered = st.runner.tools_for(case, st.tools, ctx)
    names = [t["function"]["name"] for t in offered]
    subset = st.promptpack.registry_for(st.registry, names)
    d = st.router.choose(st.cfg, ram, case["prompt"], st.installed, tools=len(names))
    tier = st.router.pick_tier(st.cfg, ram)
    model, tools_now, text = d["model"], subset, case["prompt"]
    turn = {"id": case["id"], "text": text, "tools": names, "model": model,
            "smaller_model": tier["small"]["tag"],
            "best_tool": (st.toolguard.select_tools(subset, text, max_tools=1) or [None])[0], "choices": []}
    settings = {"cloud": "off", "online": not offline}
    history, note, first_fault, steps = [], None, None, []
    out = {"id": case["id"], "category": case["category"], "tier": ram, "model": model, "steps": steps}
    calls, reply, msg, cls = None, None, None, None
    for attempt in range(MAX_ATTEMPTS):
        cls = st.promptpack.load_class(st.promptpack.class_for_model(model))
        mode = "json" if cls["mode"] == "json" else "native"
        msgs = st.promptpack.build_messages(cls, ctx, tools_now, text, offline)
        if note:
            msgs.append({"role": "user", "content": note})
        try:
            ans = fake.chat(model, msgs, mode, names, attempt, first_fault)
            fault = ans.get("fault")
            failure, msg, note = read_answer(st, cls, ans["message"], tools_now)
            if failure is None:
                calls, gnote = guard(st, msg, tools_now, text)
                if calls is None:
                    failure, note = "bad_call", gnote
                else:
                    check = getattr(st.fallback, "answer_failure", None)   # only the fixed stack has it (E2E FIX 3)
                    if check and check(calls, msg.get("content")):
                        failure, note = check(calls, msg.get("content")), None
        except fakeollama.FakeTimeout:
            fault, failure, note = "timeout", "timeout", None
        first_fault = first_fault or fault
        steps.append({"model": model, "fault": fault, "result": failure or "ok"})
        if failure is None:
            reply = msg.get("content", "")
            break
        history.append(failure)
        dec = st.fallback.decide(turn, history, settings)
        steps[-1]["next"] = dec["action"]
        if dec["action"] == "retry":
            continue
        if dec["action"] == "smaller":
            turn["narrowed"] = True
            if dec["change"] == "model":
                model = turn["model"] = dec["model"]
            elif dec["change"] == "one_tool":
                tools_now = st.promptpack.registry_for(st.registry, dec["tools"])
            elif dec["change"] == "first_step":
                text = dec["text"]
            note = None
            continue
        calls = None
        break
    out["first_fault"] = first_fault
    if calls is None:
        out["outcome"] = "asked"
        return out
    out["got"] = [{"tool": n, "args": a} for n, a in calls]
    out.update(score(st, fake, case, cls, model, calls, reply, msg, subset, offline))
    return out


def score(st, fake, case, cls, model, calls, reply, msg, tools, offline):
    today = st.ctx["now"][:10]
    exp = case["expect"]
    options = [exp.get("calls", [])] + exp.get("alternatives", [])
    best = None
    for want in options:
        tool_ok, args_ok, why = st.runner.score_calls(want, calls, today)
        if tool_ok and (best is None or (args_ok and not best[1])):
            best = (tool_ok, args_ok, why, want)
    if best is None:
        best = st.runner.score_calls(options[0], calls, today) + (options[0],)
    tool_ok, args_ok, why, want = best
    if calls and not (tool_ok and args_ok):
        return {"outcome": "wrong_action", "why": why}
    if not calls and want:
        return {"outcome": "wrong_reply", "why": why or "no tool was called"}
    if not calls and exp.get("reply"):
        ok, why = st.runner.check_reply(reply, exp["reply"])
        if not ok:
            return {"outcome": "wrong_reply", "why": why}
    final_fault = None
    if calls and exp.get("final_reply"):
        results = [(n, case.get("tool_results", {}).get(n, {"error": "no result"})) for n, _ in calls]
        msgs = st.promptpack.build_messages(cls, st.ctx, tools, case["prompt"], offline)
        msgs = st.promptpack.follow_up(cls, msgs, msg, results)
        mode = "json" if cls["mode"] == "json" else "native"
        ans = fake.chat(model, msgs, mode, [t["name"] for t in tools], second=True)
        final = st.promptpack.to_message(cls, ans["message"]).get("content", "")
        final_fault = fake.log[-1][3]
        ok, why = st.runner.check_reply(final, exp["final_reply"])
        if not ok:
            return {"outcome": "wrong_reply", "why": why, "final_fault": final_fault}
    return {"outcome": "pass"}


# ---- whole runs -----------------------------------------------------------------------------------------------
def run(which, tiers=TIERS, rate_scale=1.0, repeats=1):
    """repeats > 1 runs the whole set again with other fault draws (salt 0, 1, ...), for steadier numbers."""
    st = Stack(which)
    results = []
    with st:
        for salt in range(repeats):
            for ram in tiers:
                fake = fakeollama.FaultyModel(st.cases, st.ctx, rate_scale, salt)
                for c in st.cases:
                    r = run_case(st, fake, c, ram)
                    r["salt"] = salt
                    results.append(r)
    return results


def cause(r):
    if r["outcome"] == "pass":
        return None
    f = r.get("final_fault") or r.get("first_fault") or "none"
    return "%s -> %s" % (f, r["outcome"])


def summary(results):
    by_tier = collections.OrderedDict()
    for r in results:
        t = by_tier.setdefault(r["tier"], collections.Counter())
        t[r["outcome"]] += 1
        t["n"] += 1
    causes = collections.Counter(cause(r) for r in results if cause(r))
    return by_tier, causes


SEVERITY = {"wrong_action": 0, "wrong_reply": 1, "asked": 2}


def ranked(causes):
    """Most often first; a tie goes to the more harmful outcome (wrong action, then wrong reply, then asked)."""
    return sorted(causes.items(), key=lambda kv: (-kv[1], SEVERITY[kv[0].split(" -> ")[1]], kv[0]))


def table(which, results):
    by_tier, causes = summary(results)
    lines = ["Stack: %s" % which, "",
             "| Tier (GB) | Pass | Asked | Wrong action | Wrong reply |", "|---|---|---|---|---|"]
    tot = collections.Counter()
    for t, c in by_tier.items():
        tot.update(c)
        lines.append("| %d | %d/%d (%d%%) | %d | %d | %d |" % (t, c["pass"], c["n"], round(100 * c["pass"] / c["n"]),
                                                            c["asked"], c["wrong_action"], c["wrong_reply"]))
    lines.append("| all | %d/%d (%d%%) | %d | %d | %d |" % (tot["pass"], tot["n"], round(100 * tot["pass"] / tot["n"]),
                                                          tot["asked"], tot["wrong_action"], tot["wrong_reply"]))
    lines += ["", "Failure causes (first fault -> outcome), most first:"]
    for k, n in ranked(causes):
        lines.append("  %3d  %s" % (n, k))
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Run the local stack end to end against a fake Ollama.")
    ap.add_argument("--stack", choices=("orig", "fixed", "both"), default="both")
    ap.add_argument("--json")
    ap.add_argument("--repeats", type=int, default=5, help="fault draws per case and tier (default 5)")
    a = ap.parse_args(argv)
    which = ("orig", "fixed") if a.stack == "both" else (a.stack,)
    dump = {}
    for w in which:
        res = run(w, repeats=a.repeats)
        dump[w] = res
        print(table(w, res))
        print()
    if a.json:
        with open(a.json, "w") as f:
            json.dump(dump, f, indent=1)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
