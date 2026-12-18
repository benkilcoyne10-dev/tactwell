"""Crash grouper: group Python tracebacks by signature and show the top 5. Standard library only.

    python crashes.py crash.log               # plain table
    python crashes.py crash.log --json        # the same, as JSON
    python crashes.py logs/*.log --top 10

Input: plain log text with tracebacks in it (a time stamp on the line before "Traceback", or on the
"Traceback" line itself), or JSON lines with "time" and "traceback" fields. Both can be mixed across files.

Signature = the last exception's type + the last 3 frames of that exception (file name and function).
Line numbers and the message are left out, so the same bug still groups together after an edit or with
different values in the message. Every path and message shown has personal folder names masked:
C:\\Users\\<name>, /home/<name> and /Users/<name> become <user>. Nothing leaves the PC.
"""
import argparse
import hashlib
import json
import re
import sys
from datetime import datetime, timezone

FRAMES_IN_SIGNATURE = 3

_TIME = re.compile(r"(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2}:\d{2})(?:[.,]\d+)?(Z|[+-]\d{2}:?\d{2})?")
_FRAME = re.compile(r'^\s*File "(?P<file>[^"]+)", line (?P<line>\d+)(?:, in (?P<func>.+))?\s*$')
_EXC = re.compile(r"^(?P<type>[A-Za-z_][\w.]*(?:Error|Exception|Exit|Interrupt|Warning|Iteration|Failure)?)"
                  r"(?::\s?(?P<msg>.*))?$")
_CHAIN = ("During handling of the above exception", "The above exception was the direct cause")
_HOME = re.compile(r"(?i)(\b[A-Z]:[\\/]{1,2}Users[\\/]{1,2}|/home/|/Users/)([^\\/\s\"']+)")
_GENERIC = {"user", "username", "public", "default", "shared", "all users", "<user>", "runner"}


def mask(text):
    """Replace the personal folder name in home paths with <user>."""
    def sub(m):
        return m.group(0) if m.group(2).lower() in _GENERIC else m.group(1) + "<user>"
    return _HOME.sub(sub, text)


def _when(text):
    m = _TIME.search(text or "")
    if not m:
        return None
    zone = m.group(3) or "Z"
    zone = "+00:00" if zone == "Z" else (zone if ":" in zone else zone[:3] + ":" + zone[3:])
    try:
        return datetime.fromisoformat("%sT%s%s" % (m.group(1), m.group(2), zone)).astimezone(timezone.utc)
    except ValueError:
        return None


def _short_file(path):
    """Keep the part a reader can act on: after site-packages, else the last two parts."""
    p = mask(path).replace("\\", "/")
    if "site-packages/" in p:
        return p.split("site-packages/")[-1]
    parts = [x for x in p.split("/") if x]
    return "/".join(parts[-2:]) if len(parts) > 1 else p


def parse_block(lines):
    """One traceback (a list of lines) -> dict, or None if it has no exception line."""
    groups, frames = [], []
    exc = None
    i = 0
    while i < len(lines):
        line = lines[i].rstrip("\n")
        if any(line.startswith(c) for c in _CHAIN):
            if exc:
                groups.append((frames, exc))
            frames, exc = [], None
        elif line.startswith("Traceback"):
            frames = [] if exc is None else frames
        else:
            m = _FRAME.match(line)
            if m:
                frames.append((m.group("file"), int(m.group("line")), (m.group("func") or "?").strip()))
            elif line and not line.startswith((" ", "\t")):
                e = _EXC.match(line)
                if e and frames:
                    exc = (e.group("type"), (e.group("msg") or "").strip())
        i += 1
    if exc:
        groups.append((frames, exc))
    if not groups:
        return None
    frames, (etype, msg) = groups[-1]
    return {"type": etype, "message": mask(msg), "frames": frames, "chained": len(groups) - 1}


def signature(crash):
    top = crash["frames"][-FRAMES_IN_SIGNATURE:]
    key = crash["type"] + "|" + "|".join("%s:%s" % (_short_file(f), fn) for f, _, fn in top)
    return hashlib.sha1(key.encode("utf-8")).hexdigest()[:10], key


def split_text(text):
    """Plain log text -> [(time or None, [lines])]. A traceback ends at the first line after an
    exception line that is not part of a chain message."""
    out, cur, when, last_time = [], None, None, None
    lines = text.splitlines()
    for idx, line in enumerate(lines):
        if cur is None:
            if "Traceback (most recent call last)" in line:
                cur, when = ["Traceback (most recent call last):"], _when(line) or last_time
            else:
                t = _when(line)
                if t:
                    last_time = t
            continue
        stripped = line.rstrip()
        cur.append(stripped if stripped.startswith((" ", "\t")) else stripped.strip())
        if stripped and not stripped.startswith((" ", "\t")) and not stripped.startswith("Traceback") \
                and not any(stripped.startswith(c) for c in _CHAIN) and _EXC.match(stripped.strip()):
            nxt = next((l for l in lines[idx + 1:] if l.strip()), "")
            if not any(nxt.startswith(c) for c in _CHAIN):
                out.append((when, cur))
                cur, last_time = None, None
    if cur is not None:
        out.append((when, cur))  # cut off at the end of the file
    return out


def read_records(text):
    """Text of one file -> [(time, lines)]. JSON lines and plain text are both accepted."""
    recs, plain = [], []
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("{") and s.endswith("}"):
            try:
                obj = json.loads(s)
            except ValueError:
                plain.append(line)
                continue
            if isinstance(obj, dict) and isinstance(obj.get("traceback"), str):
                recs.append((_when(str(obj.get("time", ""))), obj["traceback"].splitlines()))
                continue
        plain.append(line)
    return recs + split_text("\n".join(plain))


class Report:
    def __init__(self):
        self.groups = {}
        self.unparsed = 0
        self.total = 0

    def add_text(self, text):
        for when, lines in read_records(text):
            crash = parse_block(lines)
            if crash is None:
                self.unparsed += 1
                continue
            self.total += 1
            sig, key = signature(crash)
            g = self.groups.get(sig)
            if g is None:
                last = crash["frames"][-1] if crash["frames"] else ("?", 0, "?")
                g = self.groups[sig] = {"signature": sig, "type": crash["type"], "key": key, "count": 0,
                                        "first": None, "last": None, "example": crash["message"],
                                        "where": "%s, in %s" % (_short_file(last[0]), last[2]),
                                        "no_time": 0}
            g["count"] += 1
            if when is None:
                g["no_time"] += 1
            else:
                g["first"] = when if g["first"] is None or when < g["first"] else g["first"]
                g["last"] = when if g["last"] is None or when > g["last"] else g["last"]

    def top(self, n=5):
        far = datetime.min.replace(tzinfo=timezone.utc)
        rows = sorted(self.groups.values(), key=lambda g: (-g["count"], -(g["last"] or far).timestamp(),
                                                           g["signature"]))
        return rows[:n]

    def as_json(self, n=5):
        def iso(t):
            return t.strftime("%Y-%m-%dT%H:%M:%SZ") if t else None
        return {"tracebacks": self.total, "groups": len(self.groups), "unparsed": self.unparsed,
                "top": [{"signature": g["signature"], "type": g["type"], "count": g["count"],
                         "first_seen": iso(g["first"]), "last_seen": iso(g["last"]), "where": g["where"],
                         "example": g["example"], "without_time": g["no_time"]} for g in self.top(n)]}

    def as_text(self, n=5):
        d = self.as_json(n)
        out = ["%d tracebacks in %d groups%s. Top %d:" % (
            d["tracebacks"], d["groups"],
            ", %d cut off or unreadable" % d["unparsed"] if d["unparsed"] else "", min(n, d["groups"]))]
        for i, g in enumerate(d["top"], 1):
            seen = "first %s, last %s" % (g["first_seen"] or "?", g["last_seen"] or "?")
            example = g["example"] if len(g["example"]) <= 80 else g["example"][:77] + "..."
            out.append("%d. %s x%d  (%s)  %s  [%s]" % (i, g["type"], g["count"], seen, g["where"], g["signature"]))
            if example:
                out.append("   e.g. %s" % example)
        return "\n".join(out)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("logs", nargs="+")
    p.add_argument("--top", type=int, default=5)
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    r = Report()
    for path in a.logs:
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                r.add_text(f.read())
        except OSError as e:
            print("can't read %s: %s" % (mask(path), e.strerror), file=sys.stderr)
            return 2
    print(json.dumps(r.as_json(a.top), indent=2, ensure_ascii=False) if a.json else r.as_text(a.top))
    return 0


if __name__ == "__main__":
    sys.exit(main())
