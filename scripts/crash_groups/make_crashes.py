"""Make a synthetic crash log (made-up paths, names and values). Standard library only.

    python make_crashes.py > crash.log
    python make_crashes.py --jsonl --seed 7 > crash.jsonl
"""
import argparse
import json
import random
from datetime import datetime, timedelta, timezone

# Made-up folder names. Built from pieces so this file itself has no home path in it.
HOMES = ["C:" + "\\Users\\" + "qzx9", "/" + "home/" + "dev42", "/" + "Users/" + "mbk7"]

BUGS = [  # (exception, message template, frames as (relative file, function))
    ("KeyError", "'{word}'", [("basil/app.py", "handle"), ("basil/skills/timer.py", "run"),
                              ("basil/skills/timer.py", "parse_duration")]),
    ("TimeoutError", "no reply from 127.0.0.1:{port} after {n} s", [("basil/app.py", "handle"),
                                                                     ("basil/models/local.py", "ask"),
                                                                     ("basil/models/local.py", "_post")]),
    ("ValueError", "invalid literal for int() with base 10: '{word}'", [("basil/app.py", "handle"),
                                                                        ("basil/skills/lights.py", "set_level")]),
    ("FileNotFoundError", "[Errno 2] No such file or directory: '{home}\\\\AppData\\\\Basil\\\\cache\\\\{n}.json'",
     [("basil/app.py", "start"), ("basil/store.py", "load")]),
    ("json.decoder.JSONDecodeError", "Expecting value: line {n} column 1 (char {port})",
     [("basil/app.py", "start"), ("basil/settings.py", "read"), ("json/__init__.py", "loads"),
      ("json/decoder.py", "decode")]),
    ("AttributeError", "'NoneType' object has no attribute 'speak'", [("basil/app.py", "handle"),
                                                                      ("basil/voice/out.py", "say")]),
    ("PermissionError", "[Errno 13] Permission denied: '{home}/basil/logs/{n}.log'",
     [("basil/app.py", "start"), ("basil/logs.py", "rotate")]),
]
WEIGHTS = [30, 18, 12, 9, 6, 4, 2]
WORDS = ["minutes", "half", "kitchen", "ten", "soon", "loud"]


def traceback_text(rng, bug, home):
    etype, msg, frames = bug
    out = ["Traceback (most recent call last):"]
    for rel, func in frames:
        base = home + ("\\basil\\" if "\\" in home else "/basil/")
        path = (base + rel.replace("/", "\\")) if "\\" in home else base + rel
        out.append('  File "%s", line %d, in %s' % (path, rng.randint(10, 400), func))
        out.append("    pass")
    message = msg.format(word=rng.choice(WORDS), port=rng.randint(1024, 65000), n=rng.randint(1, 99), home=home)
    out.append("%s: %s" % (etype, message))
    return "\n".join(out)


def make(count=81, seed=1, jsonl=False):
    rng = random.Random(seed)
    t = datetime(2026, 12, 1, 8, 0, tzinfo=timezone.utc)
    lines = []
    for _ in range(count):
        t += timedelta(minutes=rng.randint(5, 600))
        bug = rng.choices(BUGS, WEIGHTS)[0]
        tb = traceback_text(rng, bug, rng.choice(HOMES))
        stamp = t.strftime("%Y-%m-%dT%H:%M:%SZ")
        if jsonl:
            lines.append(json.dumps({"time": stamp, "level": "error", "traceback": tb}))
        else:
            lines.append("%s INFO basil: heard a request" % stamp)
            lines.append("%s ERROR basil: request failed" % stamp)
            lines.append(tb)
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--count", type=int, default=81)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--jsonl", action="store_true")
    a = ap.parse_args()
    print(make(a.count, a.seed, a.jsonl), end="")
