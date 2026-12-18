"""A small fuzzer for three parsers: the reminder time parser, the workout parser and the JSON repair.
Standard library only.

    python fuzz.py run --target time --n 5000 --seed 1            fuzz the original parser
    python fuzz.py run --target all --n 5000 --seed 1 --fixed      fuzz the fixed copies
    python fuzz.py replay --fixed                                  run every saved crash again
    python fuzz.py run --target json --n 2000 --save               save new crashes to corpus/

Inputs come from two places, half each:
  - random: words and pieces the parser knows, glued together with noise
  - mutation: a known-good seed with characters flipped, cut, repeated, or spliced with another seed

Each input is checked against the target's rules (its "oracle"). A crash is either an exception the parser
doesn't promise to raise, or an answer that breaks a rule (for example a reminder in the past). A hang is a
call that takes longer than --slow seconds. Calls run in a child process, so a call that never returns is
killed and recorded instead of stopping the run.

Crashes are grouped by kind and the line they came from, then shrunk to the shortest input that still fails
the same way.
"""
import argparse
import datetime as dt
import hashlib
import importlib.util
import json
import os
import queue
import random
import re
import subprocess
import sys
import threading
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
CORPUS = os.path.join(HERE, "corpus", "crashes.jsonl")
TARGETS = ("time", "workout", "json")
FILES = {"time": "timeparse.py", "workout": "workout_log.py", "json": "json_repair.py"}
NOW = dt.datetime(2026, 12, 2, 14, 30, tzinfo=dt.timezone(dt.timedelta(hours=-6)))
EVERY = {None, "day", "weekday", "weekend", "week", "monday", "tuesday", "wednesday", "thursday", "friday",
         "saturday", "sunday"}
STATUSES = {"ok", "repaired", "refused", "text"}
CLOCK = re.compile(r"(?<![\d:])\d+:\d\d(?::\d\d)?(?![\d:])")


# ---- loading a target ----------------------------------------------------------------------------------------
_loaded = {}


def load(target, fixed=False):
    """Import the original or fixed copy of a target from targets/ (or the folder in FUZZ_TARGETS) without
    touching sys.path."""
    key = (target, fixed)
    if key not in _loaded:
        base = os.environ.get("FUZZ_TARGETS") or os.path.join(HERE, "targets")
        path = os.path.join(base, "fixed" if fixed else "orig", FILES[target])
        name = "fuzz_%s_%s" % (target, "fixed" if fixed else "orig")
        spec = importlib.util.spec_from_file_location(name, path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _loaded[key] = mod
    return _loaded[key]


# ---- oracles: what each target promises ---------------------------------------------------------------------
class Broken(AssertionError):
    """The parser answered, but the answer breaks one of its own rules."""


def check(cond, why):
    if not cond:
        raise Broken(why)


def oracle_time(mod, text):
    try:
        p = mod.parse(text, NOW)
    except mod.Unclear:
        return "unclear"
    check(isinstance(p, mod.Parsed), "parse returned something that isn't a Parsed")
    check(isinstance(p.when, dt.datetime) and p.when.tzinfo is not None, "when isn't a timezone-aware time")
    check(p.when > NOW - dt.timedelta(minutes=1), "reminder is in the past")
    check(p.when <= NOW + mod.MAX_AHEAD, "reminder is more than two years ahead")
    check(isinstance(p.what, str) and p.what.strip(), "what is empty")
    check(p.every in EVERY, "every has an unknown value")
    check(isinstance(p.ambiguous, bool), "ambiguous isn't true or false")
    check(isinstance(p.notes, list) and all(isinstance(n, str) for n in p.notes), "notes aren't text")
    json.dumps(p.to_dict())
    return "ok"


def oracle_workout(mod, text):
    r = mod.parse(text)
    check(isinstance(r, dict) and set(r) == {"ok", "entries", "confirm", "ask"}, "answer has the wrong keys")
    check(isinstance(r["ok"], bool), "ok isn't true or false")
    check(not r["ok"] or (r["entries"] and r["confirm"]), "ok with nothing to confirm")
    check(r["ok"] or r["ask"] or not r["entries"], "not ok but no question asked")
    for e in r["entries"]:
        check(isinstance(e, dict), "an entry isn't a dict")
        for k, v in e.items():
            if isinstance(v, float):
                check(v == v and abs(v) != float("inf"), "entry %s is not a real number" % k)
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                check(v >= 0, "entry %s is negative" % k)
        mod.to_row(e, "2026-12-02")
    if r["ok"]:  # a clock like 9:99 must never become a saved time
        bad = set()
        for m in CLOCK.finditer(text):
            parts = [int(p) for p in m.group(0).split(":")]
            if any(p >= 60 for p in parts[1:]):
                bad.add(sum(p * 60 ** i for i, p in enumerate(reversed(parts))))
        check(not bad & {e.get("seconds") for e in r["entries"]}, "a clock time with 60 or more after a colon was saved")
    json.dumps(r, allow_nan=False)
    return "ok" if r["ok"] else "ask"


def oracle_json(mod, text):
    r = mod.repair(text)
    check(isinstance(r, dict) and r.get("status") in STATUSES, "unknown status")
    check(isinstance(r["fixes"], list), "fixes isn't a list")
    if r["status"] in ("ok", "repaired"):
        check(r["calls"] or r["reply"] is not None, "ok with neither a call nor a reply")
        for c in r["calls"]:
            check(isinstance(c, dict) and isinstance(c.get("name"), str) and c["name"],
                  "a call has no name")
            check(isinstance(c.get("arguments"), dict), "a call's arguments aren't an object")
    else:
        check(not r["calls"], "a refused answer still has calls")
    if r["status"] == "refused":
        check(r["reason"], "refused without a reason")
    json.dumps(r)
    mod.to_ollama(r)
    return r["status"]


ORACLES = {"time": oracle_time, "workout": oracle_workout, "json": oracle_json}


def run_one(target, text, fixed=False):
    """Run one input. Returns (outcome, bucket, detail). Outcome is 'pass' or 'crash'."""
    mod = load(target, fixed)
    try:
        sys.setrecursionlimit(1000)
        how = ORACLES[target](mod, text)
        return "pass", how, ""
    except Broken as e:
        return "crash", "rule: %s" % e, ""
    except Exception as e:  # anything the parser didn't promise to raise
        tb = traceback.extract_tb(e.__traceback__)
        own = [f for f in tb if os.path.basename(f.filename) == FILES[target]] or tb
        where = "%s:%d" % (os.path.basename(own[-1].filename), own[-1].lineno)
        return "crash", "%s at %s" % (type(e).__name__, where), str(e)[:200]


# ---- making inputs --------------------------------------------------------------------------------------------
SEEDS = {
    "time": ["remind me in 20 minutes to stretch", "tomorrow at 7", "remind me to water the plants tomorrow at 6pm",
             "every weekday at 8am take vitamins", "next friday at noon lunch", "on 12/25 at 9 call home",
             "in an hour and a half check the oven", "at 3 pick up the package", "on march 3rd at 10:15 am",
             "every monday morning team notes", "tonight at 9 lock up", "in 2.5 hours leave",
             "on dec 31 at 11:59 pm", "tomorrow evening call back", "in 45 minutes move the car"],
    "workout": ["3 sets of 10 squats at 185", "ran 5k in 28 minutes", "plank for 90 seconds",
                "bench press 4x8 at 135 and 20 push-ups", "rowed 2000 meters in 8:30", "biked 10 miles in an hour",
                "three sets of ten at one eighty five deadlift", "side plank 45 seconds each side",
                "walked 2.5 miles", "did 50 sit-ups then a 1:05:30 half marathon", "curl 5 sets of 12 at 30 kg",
                "swam 1,500 meters in half an hour", "dead hang for a minute and a half", "hiked 6 miles"],
    "json": ['{"name": "set_timer", "arguments": {"minutes": 20}}',
             "Sure! ```json\n{'name': 'lights', 'arguments': {'on': True}}\n```",
             '{"name": "a", "arguments": {"x": 1}}{"name": "b", "arguments": {"y": [1, 2,]}}',
             '{"name": "note", "arguments": "{\\"text\\": \\"hi\\"}"}', '{"reply": "Hello there"}',
             '[{"name": "a", "parameters": {"q": null}}]', '{"name": "search", "arguments": {"q": "cats"',
             '{"tool": "x", "args": {}}', "no json here at all", '{"name": "a", "name": "b"}'],
}
PIECES = {
    "time": ["remind me", "to", "in", "at", "on", "every", "each", "other", "next", "this", "tomorrow", "tonight",
             "noon", "midnight", "morning", "evening", "pm", "am", "a.m.", "p.m.", "half", "an hour", "and a half",
             "minutes", "hours", "days", "weeks", "monday", "friday", "dec", "february", "30", "31", "0", "00",
             "12", "13", "24", "25", "99", "7", "7:30", "12:00", "23:59", "1.5", "0.0001", "1e9", "99999999999",
             "/", "12/31", "2/30", "13/13", "0/0", "1st", "2nd", "3rd", "29th", ":", "::", "-", "'", ".", "’",
             " ", "٠", "\U0001f600", "\t", "\n"],
    "workout": ["sets", "of", "x", "reps", "at", "lb", "lbs", "kg", "pounds", "for", "in", "and", "then", "ran",
                "squats", "bench press", "plank", "push-ups", "rowed", "swam", "biked", "miles", "k", "km", "meters",
                "minutes", "seconds", "hour", "half", "quarter", "a", "one", "hundred", "thousand", "point", "oh",
                "and a half", "0", "1", "10", "185", "1,000", "99999999999999999999", "1e400", "0.0", ".5", "1:",
                ":30", "1:05:30", "99:99", "0:00:00", "-5", "٣", "\U0001f600", ",", ";", ".", "?", "-", "--"],
    "json": ["{", "}", "[", "]", ",", ":", '"', "'", "\\", "\\u", "\\ud800", "```", "```json\n", "name",
             '"name"', '"arguments"', "arguments", "parameters", "reply", "True", "False", "None", "null", "1",
             "-0", "1e999", "NaN", "Infinity", "0x10", '"x"', "'x'", " ", "\n", "\t", " ", "﻿", "{}",
             "[]", "{{", "]]", '{"a":', "//", "/*", "*/"],
}
NASTY = ["", " ", "\x00", "﻿", "​", "\U0001f600", "́", "9" * 40, "-" * 50, "1:" * 30, "(" * 50,
         "{" * 300, "[" * 300, "a " * 400]


def gen_random(rng, target):
    parts = PIECES[target]
    n = rng.randint(1, 12)
    out = []
    for _ in range(n):
        r = rng.random()
        if r < 0.75:
            out.append(rng.choice(parts))
        elif r < 0.9:
            out.append(rng.choice(NASTY))
        else:
            out.append("".join(chr(rng.randint(32, 0x2FF)) for _ in range(rng.randint(1, 4))))
    sep = rng.choice([" ", " ", " ", "", "  "])
    return sep.join(out)


def mutate(rng, target, text):
    seeds = SEEDS[target]
    for _ in range(rng.randint(1, 4)):
        op = rng.randrange(8)
        i = rng.randint(0, len(text))
        if op == 0 and text:                                   # delete a slice
            j = min(len(text), i + rng.randint(1, 6))
            text = text[:i] + text[j:]
        elif op == 1:                                          # insert a known piece
            text = text[:i] + rng.choice(PIECES[target]) + text[i:]
        elif op == 2:                                          # insert a nasty piece
            text = text[:i] + rng.choice(NASTY) + text[i:]
        elif op == 3 and text:                                 # flip one character
            i = min(i, len(text) - 1)
            text = text[:i] + chr(max(1, ord(text[i]) + rng.choice([-1, 1, 7, -7, 32]))) + text[i + 1:]
        elif op == 4 and text:                                 # repeat a slice
            j = min(len(text), i + rng.randint(1, 8))
            text = text[:i] + text[i:j] * rng.randint(2, 30) + text[j:]
        elif op == 5:                                          # splice with another seed
            other = rng.choice(seeds)
            text = text[:i] + other[rng.randint(0, len(other)):]
        elif op == 6:                                          # cut the end off
            text = text[:i]
        else:                                                  # swap a number
            text = text[:i] + str(rng.choice([0, 1, 13, 24, 25, 60, 99, 366, 10 ** 9, 10 ** 30])) + text[i:]
    return text


def inputs(target, n, seed):
    rng = random.Random("%s:%d" % (target, seed))
    for s in SEEDS[target]:
        yield s
    for _ in range(n):
        if rng.random() < 0.5:
            yield gen_random(rng, target)
        else:
            yield mutate(rng, target, rng.choice(SEEDS[target]))


# ---- shrinking ----------------------------------------------------------------------------------------------
def shrink(target, text, bucket, fixed=False, budget=2000):
    """Delta-debugging: drop chunks, then single characters, while the same bucket still fails."""
    def same(t):
        nonlocal budget
        budget -= 1
        return run_one(target, t, fixed)[:2] == ("crash", bucket)

    n = 2
    while len(text) >= 2 and budget > 0:
        size = max(1, len(text) // n)
        cut = False
        for i in range(0, len(text), size):
            cand = text[:i] + text[i + size:]
            if same(cand):
                text, n, cut = cand, max(n - 1, 2), True
                break
        if not cut:
            if size == 1:
                break
            n = min(len(text), n * 2)
    # tidy spaces where it still fails
    for cand in (" ".join(text.split()), text.strip()):
        if cand != text and cand and budget > 0 and same(cand):
            text = cand
    return text


# ---- the child process and the watchdog ---------------------------------------------------------------------
def worker(target, fixed):
    """Read one JSON input per line, run it, write one JSON result per line."""
    for line in sys.stdin:
        text = json.loads(line)
        t0 = time.perf_counter()
        out, bucket, detail = run_one(target, text, fixed)
        sys.stdout.write(json.dumps([out, bucket, detail, time.perf_counter() - t0]) + "\n")
        sys.stdout.flush()


class Child:
    def __init__(self, target, fixed):
        args = [sys.executable, "-B", os.path.abspath(__file__), "worker", "--target", target]
        if fixed:
            args.append("--fixed")
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8")
        self.p = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                                  encoding="utf-8", env=env)
        self.q = queue.Queue()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for line in self.p.stdout:
            self.q.put(line)
        self.q.put(None)

    def ask(self, text, timeout):
        self.p.stdin.write(json.dumps(text) + "\n")
        self.p.stdin.flush()
        line = self.q.get(timeout=timeout)
        if line is None:
            raise queue.Empty
        return json.loads(line)

    def close(self):
        try:
            self.p.stdin.close()
        except OSError:
            pass
        if self.p.poll() is None:
            self.p.kill()
        self.p.wait()
        self.p.stdout.close()


def fuzz(target, n, seed, fixed=False, slow=1.0, hang=10.0, log=None):
    """Returns {"runs", "outcomes", "crashes": {bucket: {"input", "detail", "count"}}}."""
    child = Child(target, fixed)
    found, outcomes, runs = {}, {}, 0
    try:
        for text in inputs(target, n, seed):
            runs += 1
            try:
                out, bucket, detail, secs = child.ask(text, hang)
            except queue.Empty:
                child.close()
                child = Child(target, fixed)
                out, bucket, detail, secs = "crash", "hang: no answer in %gs" % hang, "", hang
            if out == "pass" and secs > slow:
                out, bucket = "crash", "slow: over %gs" % slow
            if out == "pass":
                outcomes[bucket] = outcomes.get(bucket, 0) + 1
                continue
            if bucket in found:
                found[bucket]["count"] += 1
                if len(text) < len(found[bucket]["input"]):
                    found[bucket]["input"] = text
            else:
                found[bucket] = {"input": text, "detail": detail, "count": 1}
                if log:
                    log("new: %s  %r" % (bucket, text[:80]))
    finally:
        child.close()
    for bucket, c in found.items():
        if not bucket.startswith(("hang", "slow")):
            c["input"] = shrink(target, c["input"], bucket, fixed)
    return {"runs": runs, "outcomes": outcomes, "crashes": found}


# ---- the saved corpus ---------------------------------------------------------------------------------------
def read_corpus(path=CORPUS):
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def save(target, crashes, path=CORPUS):
    have = {(c["target"], c["input"]) for c in read_corpus(path)}
    added = 0
    with open(path, "a", encoding="utf-8", newline="\n") as f:
        for bucket, c in sorted(crashes.items()):
            if (target, c["input"]) in have:
                continue
            row = {"id": hashlib.sha256((target + "\0" + c["input"]).encode()).hexdigest()[:10],
                   "target": target, "input": c["input"], "bucket": bucket}
            f.write(json.dumps(row, ensure_ascii=True) + "\n")
            added += 1
    return added


def replay(fixed, path=CORPUS):
    """Run every saved input once. Returns a list of (row, outcome, bucket)."""
    out = []
    for row in read_corpus(path):
        o, b, _ = run_one(row["target"], row["input"], fixed)
        out.append((row, o, b))
    return out


# ---- command line --------------------------------------------------------------------------------------------
def main(argv=None):
    ap = argparse.ArgumentParser(description="Fuzz the time, workout and JSON repair parsers.")
    ap.add_argument("cmd", choices=["run", "replay", "worker"])
    ap.add_argument("--target", default="all", choices=TARGETS + ("all",))
    ap.add_argument("--n", type=int, default=3000, help="inputs per target (default 3000)")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--fixed", action="store_true", help="use targets/fixed instead of targets/orig")
    ap.add_argument("--slow", type=float, default=1.0, help="seconds before a call counts as slow")
    ap.add_argument("--save", action="store_true", help="add new crashes to corpus/crashes.jsonl")
    a = ap.parse_args(argv)
    if a.cmd == "worker":
        worker(a.target, a.fixed)
        return 0
    which = "fixed" if a.fixed else "original"
    if a.cmd == "replay":
        res = replay(a.fixed)
        bad = [(r, b) for r, o, b in res if o == "crash"]
        for r, b in bad:
            print("still fails: %s %s  %s" % (r["target"], r["id"], b))
        print("replay (%s): %d saved inputs, %d still fail" % (which, len(res), len(bad)))
        return 1 if bad else 0
    total = 0
    for t in (TARGETS if a.target == "all" else (a.target,)):
        r = fuzz(t, a.n, a.seed, a.fixed, a.slow)
        total += len(r["crashes"])
        print("%s (%s): %d inputs, %d crash kinds" % (t, which, r["runs"], len(r["crashes"])))
        for bucket, c in sorted(r["crashes"].items()):
            print("  %-60s x%-4d shortest: %r" % (bucket[:60], c["count"], c["input"][:70]))
        if a.save:
            print("  saved %d new to corpus" % save(t, r["crashes"]))
    return 1 if total else 0


if __name__ == "__main__":
    raise SystemExit(main())
