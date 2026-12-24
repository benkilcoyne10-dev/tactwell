"""Check a privacy data map, CHECK.md or PRIVACY-DATA-MAP.md against the install layout.json.

    python layout_check.py MAP_OR_MD [...]

Two rules, both must hold:
  1. Every path listed is allowed by the layout: a user path (data/chat), the same path in the old layout
     (app/data/chat), or a user root left in a version folder (app.previous/data, app.new/.env).
  2. Every user path the layout names (data/chat, voices, .env ...) is listed. An old map that lists only
     app/data/... fails here, because after a safe update those folders are empty.
Exit 0 clean, 1 problems, 2 bad usage.
"""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def load_layout(path=os.path.join(HERE, "layout.json")):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def allowed(lay):
    ok = set()
    for c in lay["categories"]:
        for p in c["paths"]:
            ok.add(p)
            ok.add(lay["legacy_prefix"] + p)
    for v in lay["version_folders"]:
        if v != "app":
            for r in lay["user_roots"]:
                ok.add(v + "/" + r)
    return ok


def required(lay):
    return {p for c in lay["categories"] for p in c["paths"]}


PATH_RE = re.compile(r"(?<![\w./-])((?:app(?:\.\w+)?/)?(?:data(?:/[\w.]+)*|voices|\.env))(?![\w/-])")


def paths_in(path):
    """Paths from a data map (json) or from a CHECK.md / PRIVACY-DATA-MAP.md (one per comma-separated cell)."""
    with open(path, encoding="utf-8") as f:
        text = f.read()
    if path.endswith(".json"):
        return [p for c in json.loads(text)["categories"] for p in c["paths"]]
    out = []
    for line in text.splitlines():
        if line.startswith("- [ ] ") and ": " in line and not re.match(r"- \[ \] P\d+:", line):
            out += [x.strip() for x in line.split(": ", 1)[1].split(",")]
        elif line.startswith("| `") and line.count("|") == 5:
            out += [x.strip() for x in line.strip().strip("|").split("|")[2].split(",")]
    return out


def problems(path, lay=None):
    lay = lay or load_layout()
    got = paths_in(path)
    ok = allowed(lay)
    probs = [f"{path}: {p} is not in the D12-2 layout" for p in got if p not in ok]
    probs += [f"{path}: missing {p}, where the D12-2 layout keeps this data now" for p in sorted(required(lay) - set(got))]
    if not got:
        probs.append(f"{path}: no paths found")
    return probs


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    probs = []
    for p in argv[1:]:
        probs += problems(p)
    for p in probs:
        print(p)
    print("all paths match the D12-2 layout" if not probs else f"{len(probs)} problems")
    return 1 if probs else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
