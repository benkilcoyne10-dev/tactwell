"""Check a log folder, or a bug bundle zip, for private data that should have been taken out. Read only.

    python logscan.py LOGS_FOLDER                 exit 1 and list each hit, or exit 0 "clean"
    python logscan.py support-bundle.zip          the same, inside the zip (and zips inside it, one level)
    python logscan.py LOGS_FOLDER --all           also card numbers, ID numbers, IP and hardware addresses
    python logscan.py LOGS_FOLDER --json          the report as JSON

What counts as a hit: anything redact2.Redactor2 would take out of a line. By default that's tokens and keys,
emails, phone numbers, street addresses and home folder paths (C:\\Users\\name, /home/name). File names inside
a zip are checked too.

A hit is reported as file, line, column and kind. The matched text itself is never printed, so the report is
safe to paste into a bug.

Skipped, and listed as skipped: links, files over --max-mb (default 20), and files that aren't text (a NUL byte in
the first 8 KB). Exit 0 clean, 1 hits found, 2 bad arguments or nothing to read.
Standard library only.
"""
import argparse
import io
import json
import os
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import redact2  # noqa: E402

DEFAULT_KINDS = ("token", "email", "phone", "address", "home path")
EXTRA_KINDS = ("card", "id", "ip", "mac")


class Scan:
    def __init__(self, kinds=DEFAULT_KINDS, max_bytes=20 * 1024 * 1024):
        self.kinds = set(kinds)
        self.max_bytes = max_bytes
        self.hits, self.skipped, self.files = [], [], 0
        self.r = redact2.Redactor2(name_fields=False)

    # -- one piece of text ----------------------------------------------------------------------------------
    def text(self, where, text):
        self.files += 1
        for n, line in enumerate(text.splitlines(), 1):
            self.line(where, n, line)

    def line(self, where, n, line):
        found = redact2.find(line, self.r)
        kinds = sorted(k for k in found if k in self.kinds)
        if kinds:
            col = self._column(line)
            self.hits.append({"file": where, "line": n, "column": col, "kinds": kinds})

    def _column(self, line):
        clean = self.r.redact(line)
        i = 0
        while i < len(line) and i < len(clean) and line[i] == clean[i]:
            i += 1
        return i + 1

    def data(self, where, raw, depth=0):
        if len(raw) > self.max_bytes:
            self.skipped.append((where, "over the size limit"))
            return
        if raw[:4] == b"PK\x03\x04":
            if depth >= 2:
                self.skipped.append((where, "a zip inside a zip inside a zip"))
                return
            self.zip(where, raw, depth + 1)
            return
        if b"\x00" in raw[:8192]:
            self.skipped.append((where, "not text"))
            return
        text = raw.decode("utf-8-sig", errors="replace")
        self.text(where, text)

    def zip(self, where, raw, depth):
        try:
            z = zipfile.ZipFile(io.BytesIO(raw))
        except zipfile.BadZipFile:
            self.skipped.append((where, "a broken zip"))
            return
        with z:
            for info in z.infolist():
                inner = "%s!%s" % (where, info.filename)
                self.line(where, 0, info.filename)        # line 0: the member's name
                if info.is_dir():
                    continue
                if info.file_size > self.max_bytes:
                    self.skipped.append((inner, "over the size limit"))
                    continue
                self.data(inner, z.read(info), depth)

    # -- files and folders ------------------------------------------------------------------------------------
    def path(self, p):
        if os.path.islink(p):
            self.skipped.append((p, "a link"))
            return
        if os.path.isdir(p):
            for root, dirs, files in os.walk(p):
                dirs[:] = sorted(d for d in dirs if not os.path.islink(os.path.join(root, d)))
                for f in sorted(files):
                    self.path(os.path.join(root, f))
            return
        if os.path.getsize(p) > self.max_bytes:
            self.skipped.append((p, "over the size limit"))
            return
        with open(p, "rb") as f:
            self.data(p, f.read())

    def report(self):
        lines = []
        for h in self.hits:
            lines.append("%s:%d:%d: %s" % (h["file"], h["line"], h["column"], ", ".join(h["kinds"])))
        for where, why in self.skipped:
            lines.append("skipped %s (%s)" % (where, why))
        kinds = {}
        for h in self.hits:
            for k in h["kinds"]:
                kinds[k] = kinds.get(k, 0) + 1
        if self.hits:
            lines.append("FAIL: %d lines with private data in %d files read (%s)" % (
                len(self.hits), self.files, ", ".join("%s %d" % kv for kv in sorted(kinds.items()))))
        else:
            lines.append("clean: %d files read, nothing private found" % self.files)
        return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Fail when a log folder or bug bundle still holds private data.")
    ap.add_argument("target", nargs="+", help="log folders, log files or bundle zips")
    ap.add_argument("--all", action="store_true", help="also card and ID numbers, IP and hardware addresses")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--max-mb", type=float, default=20)
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return 2 if e.code else 0
    kinds = DEFAULT_KINDS + (EXTRA_KINDS if a.all else ())
    s = Scan(kinds, int(a.max_mb * 1024 * 1024))
    for t in a.target:
        if not os.path.lexists(t):
            print("not found: %s" % t, file=sys.stderr)
            return 2
        s.path(t)
    if not s.files:
        print("nothing to read" + ("; skipped %d" % len(s.skipped) if s.skipped else ""), file=sys.stderr)
        return 2
    if a.json:
        print(json.dumps({"hits": s.hits, "skipped": [list(x) for x in s.skipped], "files": s.files}, indent=1))
    else:
        print(s.report())
    return 1 if s.hits else 0


if __name__ == "__main__":
    raise SystemExit(main())
