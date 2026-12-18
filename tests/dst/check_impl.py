"""Run vectors.json against any implementation.

    python check_impl.py                     check this package's reference (dst.py)
    python check_impl.py path/to/module.py   check another module

The module needs four functions (strings in, as in vectors.json):
    api_to_local(utc)                        -> "2026-03-08T03:00 CDT"
    api_is_quiet(utc, start, end)            -> True or False
    api_next_fire(after_utc, "21:00")        -> "2026-03-08T02:00Z"
    api_ramp_level(utc, "2026-03-08", "06:30", 30) -> 0 to 100
A missing function skips its group and says so. Exit code 1 if any vector fails.
"""
import importlib.util
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def load(path):
    spec = importlib.util.spec_from_file_location("impl_under_test", path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


GROUPS = {
    "to_local": ("api_to_local", lambda f, c: f(c["utc"]), "local"),
    "quiet": ("api_is_quiet", lambda f, c: f(c["utc"], c["start"], c["end"]), "quiet"),
    "next_fire": ("api_next_fire", lambda f, c: f(c["after"], c["daily"]), "fire"),
    "ramp": ("api_ramp_level", lambda f, c: f(c["utc"], c["day"], c["end"], c["minutes"]), "level"),
}


def check(mod, vectors):
    """{group: (passed, failed, [first failures])}; a missing function gives None."""
    out = {}
    for g, (name, call, key) in GROUPS.items():
        f = getattr(mod, name, None)
        if f is None:
            out[g] = None
            continue
        ok, bad, notes = 0, 0, []
        for c in vectors[g]:
            try:
                got = call(f, c)
            except Exception as e:  # report, keep going
                got = f"error: {type(e).__name__}"
            if got == c[key]:
                ok += 1
            else:
                bad += 1
                if len(notes) < 5:
                    notes.append(f"{g}: {json.dumps({k: c[k] for k in c if k not in (key, 'why')})} "
                                 f"want {c[key]!r} got {got!r} ({c['why']})")
        out[g] = (ok, bad, notes)
    return out


def main(argv):
    path = argv[1] if len(argv) > 1 else os.path.join(HERE, "dst.py")
    with open(os.path.join(HERE, "vectors.json"), encoding="utf-8") as f:
        vectors = json.load(f)
    res = check(load(path), vectors)
    failed = 0
    for g, r in res.items():
        if r is None:
            print(f"{g}: skipped (no {GROUPS[g][0]})")
            continue
        ok, bad, notes = r
        failed += bad
        print(f"{g}: {ok} pass, {bad} fail")
        for n in notes:
            print("   " + n)
    print("all vectors pass" if not failed else f"{failed} vectors fail")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
