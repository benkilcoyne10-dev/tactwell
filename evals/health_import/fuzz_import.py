"""Fuzz the D12-1 health importers (Apple Health XML, WHOOP CSV, Garmin JSON). Standard library only.

    python fuzz_import.py run --target all --n 1500 --seed 1          fuzz importers/orig (the D12-1 fixed copies)
    python fuzz_import.py run --target all --n 1500 --seed 1 --fixed  fuzz importers/fixed (this package's fixes)
    python fuzz_import.py run --target whoop --save                   add new crashes to crash_corpus.py
    python fuzz_import.py replay [--fixed]                            run every saved crash again

Each input is one seed file from seeds.py (written to a temp folder) with mutations: characters flipped, cut or repeated, lines repeated
or dropped, and numbers, dates and offsets swapped for odd values. It is written to a temp folder and read
by the importer, then normalized the way D12-1 does.

What counts as a crash (the rules every importer promises):
  - any exception other than the importer's own error class (ExportError or LayoutError)
  - a day whose date is not a real YYYY-MM-DD date
  - a number that is negative, not finite, or impossible: over 1440 minutes in a day, a heart rate over 300,
    over 500000 steps
  - a workout start that is not YYYY-MM-DDTHH:MM, or an offset that is not +-HH:MM within 14 hours
  - a call over 5 seconds (slow)
"""
import argparse
import ast
import datetime as dt
import importlib.util
import json
import math
import os
import random
import re
import shutil
import sys
import tempfile
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
CORPUS = os.path.join(HERE, "crash_corpus.py")
TARGETS = ("apple", "whoop", "garmin")
MODS = {"apple": "apple_health", "whoop": "whoop", "garmin": "garmin"}
SEEDS = {"apple": ["apple_export.xml"],
         "whoop": ["whoop/physiological_cycles.csv", "whoop/sleeps.csv", "whoop/workouts.csv"],
         "garmin": ["garmin/UDSFile_2026.json", "garmin/2026_sleepData.json", "garmin/summarizedActivities.json"]}
ODD = ["-1", "0", "1e309", "nan", "NaN", "-0", "99999999999", "1440", "1441", "", " ", "3,5", "1e-9", "∞",
       "２３", "0x1F", "1_000", "+5", "-99999"]
ODD_DATES = ["2026-02-30", "2026-13-01", "0000-01-01", "9999-12-31", "2026-03-0", "2026-3-4", "", "20260304"]
ODD_TIMES = ["25:00:00", "23:61:00", "24:00:00", "-1:00:00", "99:99:99", "23:59:60", "1:2:3"]
ODD_OFFS = ["+99:00", "-14:30", "+14:01", "UTC+25:00", "Z", "+0600", "UTC-06:30", "-00:00"]
NUM = re.compile(r"(?<![\w.:-])\d+(?:\.\d+)?(?![\w.:])")
DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
CLOCK = re.compile(r"\d{2}:\d{2}:\d{2}")
OFF = re.compile(r"(?:UTC)?[+-]\d{2}:?\d{2}")
SLOW = 5.0
_mods = {}


def load(target, fixed=False):
    key = (target, fixed)
    if key not in _mods:
        base = os.path.join(HERE, "importers", "fixed" if fixed else "orig")
        spec = importlib.util.spec_from_file_location(f"imp_{target}_{fixed}", os.path.join(base, MODS[target] + ".py"))
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        _mods[key] = m
    return _mods[key]


def _normalize():
    if "norm" not in _mods:
        spec = importlib.util.spec_from_file_location("norm_copy", os.path.join(HERE, "normalize.py"))
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        _mods["norm"] = m
    return _mods["norm"]


def seed_text(rel):
    if "seeds" not in _mods:
        spec = importlib.util.spec_from_file_location("fuzz_seeds", os.path.join(HERE, "seeds.py"))
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        _mods["seeds"] = m
    return _mods["seeds"].TEXTS[rel]


# ---- inputs ---------------------------------------------------------------------------------------------------
def mutate(rng, text):
    for _ in range(rng.randint(1, 4)):
        k = rng.randrange(9)
        if k == 0 and text:
            i = rng.randrange(len(text))
            text = text[:i] + rng.choice("<>&\"',;:\n\x00é﻿{}[]-") + text[i + 1:]
        elif k == 1 and text:
            i = rng.randrange(len(text))
            text = text[:i]
        elif k == 2 and text:
            i, j = sorted(rng.randrange(len(text)) for _ in range(2))
            text = text[:j] + text[i:j] * rng.randint(1, 3) + text[j:]
        elif k == 3:
            lines = text.split("\n")
            if len(lines) > 2:
                i = rng.randrange(1, len(lines))
                if rng.random() < 0.5:
                    del lines[i]
                else:
                    lines.insert(i, lines[rng.randrange(1, len(lines))])
            text = "\n".join(lines)
        elif k in (4, 5):
            ms = list(NUM.finditer(text))
            if ms:
                m = rng.choice(ms)
                text = text[:m.start()] + rng.choice(ODD) + text[m.end():]
        elif k == 6:
            ms = list(DATE.finditer(text))
            if ms:
                m = rng.choice(ms)
                text = text[:m.start()] + rng.choice(ODD_DATES) + text[m.end():]
        elif k == 7:
            ms = list(CLOCK.finditer(text))
            if ms:
                m = rng.choice(ms)
                text = text[:m.start()] + rng.choice(ODD_TIMES) + text[m.end():]
        else:
            ms = list(OFF.finditer(text))
            if ms:
                m = rng.choice(ms)
                text = text[:m.start()] + rng.choice(ODD_OFFS) + text[m.end():]
    return text


def inputs(target, n, seed):
    rng = random.Random(f"{target}:{seed}")
    files = SEEDS[target]
    for _ in range(n):
        which = rng.randrange(len(files))
        yield files[which], mutate(rng, seed_text(files[which]))


# ---- running one input and the rules --------------------------------------------------------------------------
class Broken(AssertionError):
    pass


def check(cond, why):
    if not cond:
        raise Broken(why)


def _num_ok(v, hi, what):
    if v is None:
        return
    check(isinstance(v, (int, float)) and not isinstance(v, bool), f"{what} is not a number")
    check(math.isfinite(v), f"{what} is not finite")
    check(v >= 0, f"{what} is negative")
    check(v <= hi, f"{what} is impossible (over {hi})")


def oracle(rows):
    for r in rows:
        try:
            dt.date.fromisoformat(r["date"])
            ok = bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}", r["date"]))
        except (TypeError, ValueError):
            ok = False
        check(ok, "a day's date is not a real YYYY-MM-DD date")
        for k in ("sleep_minutes", "in_bed_minutes", "nap_minutes", "deep_minutes", "light_minutes",
                  "rem_minutes", "awake_minutes"):
            _num_ok(r.get(k), 1440, k)
        _num_ok(r.get("steps"), 500000, "steps")
        _num_ok(r.get("resting_hr_bpm"), 300, "resting heart rate")
        _num_ok(r.get("hrv_ms"), 3000, "HRV")
        for w in r.get("workouts") or []:
            _num_ok(w.get("minutes"), 1440, "workout minutes")
            _num_ok(w.get("km"), 1000, "workout km")
            _num_ok(w.get("kcal"), 20000, "workout kcal")
            s = w.get("start_local")
            if s is not None:
                try:
                    dt.datetime.strptime(s, "%Y-%m-%dT%H:%M")
                    good = len(s) == 16
                except (TypeError, ValueError):
                    good = False
                check(good, "a workout start is not YYYY-MM-DDTHH:MM")
            o = w.get("utc_offset")
            if o is not None:
                m = re.fullmatch(r"([+-])(\d{2}):(\d{2})", str(o))
                check(bool(m) and int(m.group(2)) * 60 + int(m.group(3)) <= 14 * 60 and int(m.group(3)) < 60,
                      "a workout offset is not +-HH:MM within 14 hours")


def run_one(target, rel, text, fixed=False):
    """None if fine, else {"kind", "where", "msg"}."""
    mod = load(target, fixed)
    norm = _normalize()
    own = tuple(getattr(mod, n) for n in ("ExportError", "LayoutError") if hasattr(mod, n))
    tmp = tempfile.mkdtemp(prefix="fz_")
    try:
        paths = []
        for f in SEEDS[target]:
            p = os.path.join(tmp, os.path.basename(f))
            with open(p, "w", encoding="utf-8", newline="", errors="surrogatepass") as fh:
                fh.write(text if f == rel else seed_text(f))
            paths.append(p)
        t0 = time.monotonic()
        try:
            if target == "apple":
                days, _ = mod.read(paths[0])
                rows = norm.normalize_apple(days)
            elif target == "whoop":
                days, _ = mod.read(paths)
                rows = norm.normalize_whoop(days)
            else:
                days, _ = mod.read(paths, default_tz=None) if "default_tz" in mod.read.__code__.co_varnames \
                    else mod.read(paths)
                rows = norm.normalize_garmin(days)
            oracle(rows)
        except own:
            return None
        except Broken as e:
            return {"kind": "rule", "where": "", "msg": str(e)}
        except Exception as e:  # noqa: BLE001 - every other exception is what we are looking for
            tb = traceback.extract_tb(e.__traceback__)
            last = next((f for f in reversed(tb) if "importers" in f.filename or "normalize" in f.filename), tb[-1])
            return {"kind": type(e).__name__, "where": f"{os.path.basename(last.filename)}:{last.lineno}",
                    "msg": str(e)[:120]}
        if time.monotonic() - t0 > SLOW:
            return {"kind": "slow", "where": "", "msg": f"over {SLOW} s"}
        return None
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def bucket(r):
    return (r["kind"], r["where"], r["msg"] if r["kind"] == "rule" else "")


def shrink(target, rel, text, b, fixed=False, budget=400):
    """Cut lines, then characters, while the same bucket still fails."""
    def same(t):
        r = run_one(target, rel, t, fixed)
        return r is not None and bucket(r) == b
    lines = text.split("\n")
    i = 1
    while i < len(lines) and budget > 0:
        trial = lines[:i] + lines[i + 1:]
        budget -= 1
        if same("\n".join(trial)):
            lines = trial
        else:
            i += 1
    text = "\n".join(lines)
    step = max(1, len(text) // 8)
    while step >= 1 and budget > 0:
        i, changed = 0, False
        while i < len(text) and budget > 0:
            trial = text[:i] + text[i + step:]
            budget -= 1
            if trial and same(trial):
                text, changed = trial, True
            else:
                i += step
        if not changed:
            step //= 2
    return text


def fuzz(target, n, seed, fixed=False, do_shrink=True):
    found = {}
    for rel, text in inputs(target, n, seed):
        r = run_one(target, rel, text, fixed)
        if r:
            b = bucket(r)
            if b not in found:
                found[b] = {"target": target, "file": rel, "input": text, "kind": r["kind"], "where": r["where"],
                            "msg": r["msg"], "count": 0}
            found[b]["count"] += 1
            if len(text) < len(found[b]["input"]):
                found[b]["input"] = text
    if do_shrink:
        for b, c in found.items():
            c["input"] = shrink(target, c["file"], c["input"], b, fixed)
    return list(found.values())


def read_corpus(path=CORPUS):
    """The CRASHES list in crash_corpus.py, read as a literal (never run)."""
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        tree = ast.parse(f.read())
    for node in tree.body:
        if isinstance(node, ast.Assign) and node.targets[0].id == "CRASHES":
            return ast.literal_eval(node.value)
    return []


def save(crashes, path=CORPUS):
    have = read_corpus(path)
    keys = {(c["target"], c["kind"], c["where"], c["msg"] if c["kind"] == "rule" else "") for c in have}
    added = 0
    for c in crashes:
        k = (c["target"], c["kind"], c["where"], c["msg"] if c["kind"] == "rule" else "")
        if k not in keys:
            have.append({x: c[x] for x in ("target", "file", "kind", "where", "msg", "input")})
            keys.add(k)
            added += 1
    with open(path, "w", encoding="utf-8") as f:
        f.write('"""Every crash kind the importer fuzzer found: the shortest input for each. Written by '
                'fuzz_import.py --save.\n\nKept as Python so a release zip holds nothing shaped like a health export. '
                'Synthetic data only.\n"""\n\nCRASHES = [\n')
        for c in have:
            f.write("    %r,\n" % (c,))
        f.write("]\n")
    return added


def replay(fixed=False, path=CORPUS):
    out = []
    for c in read_corpus(path):
        out.append((c, run_one(c["target"], c["file"], c["input"], fixed)))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--target", default="all", choices=TARGETS + ("all",))
    r.add_argument("--n", type=int, default=1500)
    r.add_argument("--seed", type=int, default=1)
    r.add_argument("--fixed", action="store_true")
    r.add_argument("--save", action="store_true")
    p = sub.add_parser("replay")
    p.add_argument("--fixed", action="store_true")
    a = ap.parse_args(argv)
    if a.cmd == "replay":
        res = replay(a.fixed)
        bad = [(c, x) for c, x in res if x]
        for c, x in bad:
            print(f"still fails: {c['target']} {c['kind']} {c['where']} {c['msg']}")
        print(f"{len(res)} saved crashes, {len(bad)} still fail ({'fixed' if a.fixed else 'original'})")
        return 1 if bad else 0
    total = 0
    for t in (TARGETS if a.target == "all" else (a.target,)):
        crashes = fuzz(t, a.n, a.seed, a.fixed)
        total += len(crashes)
        print(f"{t} ({'fixed' if a.fixed else 'original'}): {a.n} inputs, {len(crashes)} crash kinds")
        for c in sorted(crashes, key=lambda c: -c["count"]):
            print(f"  {c['kind']} {c['where']} {c['msg']}  x{c['count']}  shortest: {c['input'][:70]!r}")
        if a.save:
            print(f"  saved {save(crashes)} new")
    return 1 if total else 0


if __name__ == "__main__":
    sys.exit(main())
