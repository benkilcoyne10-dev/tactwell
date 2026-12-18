"""D12-2: the D11-28 log scanner, pointed at an install folder instead of a log folder. Read only.

    python logscan2.py --install INSTALL_FOLDER          scan every place logs can be (LAYOUT.md)
    python logscan2.py --install INSTALL_FOLDER --all    also card and ID numbers, IP and hardware addresses
    python logscan2.py --install INSTALL_FOLDER --json

The folder is the one that holds app. Logs are in data/logs and data/status.json beside app; an install that
has not had a safe update yet keeps them in app/data; and old updates can leave copies in app.previous,
app.failed, app.discard or app.new. All of these that exist are scanned, so private data can't hide in a
place the old scanner was never pointed at.

Exit 0 clean, 1 private data found, 2 bad arguments or no logs found. The matched text is never printed.
Standard library only. logscan.py, redact2.py and redact68.py are the D11-28 files, unchanged.
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import layout  # noqa: E402
import logscan  # noqa: E402

MSG_LAYOUT = "Layout: %s"
MSG_MIXED = ("Warning: user data is in two places, beside app and inside app. Both were scanned. "
             "Don't delete either copy; see LAYOUT.md.")
MSG_PLACES = "Scanned: %s"
MSG_NONE = "No logs found under %s (looked in data/logs, data/status.json and the same inside each version folder)."
WORDS = {layout.NEW: "new (user data beside app)", layout.OLD: "old (user data inside app, no safe update yet)",
         layout.MIXED: "mixed (user data in both places)", layout.NONE: "none (no user data yet)"}


def scan_install(root, kinds=logscan.DEFAULT_KINDS, max_bytes=20 * 1024 * 1024):
    """Returns (layout, places, Scan)."""
    kind = layout.detect(root)
    places = layout.log_places(root)
    s = logscan.Scan(kinds, max_bytes)
    for p in places:
        s.path(os.path.join(root, *p.split("/")))
    return kind, places, s


def main(argv=None):
    ap = argparse.ArgumentParser(description="Scan every place an install keeps logs for private data.")
    ap.add_argument("--install", required=True, help="the install folder (the one that holds app)")
    ap.add_argument("--all", action="store_true", help="also card and ID numbers, IP and hardware addresses")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--max-mb", type=float, default=20)
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return 2 if e.code else 0
    if not os.path.isdir(a.install):
        print("not a folder: %s" % a.install, file=sys.stderr)
        return 2
    kinds = logscan.DEFAULT_KINDS + (logscan.EXTRA_KINDS if a.all else ())
    kind, places, s = scan_install(a.install, kinds, int(a.max_mb * 1024 * 1024))
    if not places or not s.files:
        print(MSG_NONE % a.install, file=sys.stderr)
        return 2
    if a.json:
        print(json.dumps({"layout": kind, "places": places, "hits": s.hits,
                          "skipped": [list(x) for x in s.skipped], "files": s.files}, indent=1))
    else:
        print(MSG_LAYOUT % WORDS[kind])
        if kind == layout.MIXED:
            print(MSG_MIXED)
        print(MSG_PLACES % ", ".join(places))
        print(s.report())
    return 1 if s.hits else 0


if __name__ == "__main__":
    raise SystemExit(main())
