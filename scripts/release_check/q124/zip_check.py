"""Checks a release zip before it goes out: lists what's inside, prints its SHA-256, and fails on files that
must never ship.

    python zip_check.py release.zip [--allow allow.txt] [--json out.json] [--quiet]

Fails on: .env files, keys and tokens, databases, health exports, personal paths, caches, unsafe entry names
(absolute, "..", duplicates) and encrypted entries it can't look inside. Secrets and personal data are found by
the release scan (package 106, hardened in 109), which never prints the values it finds.
Exit 0 clean, 1 something must come out, 2 the zip can't be read.
"""
import argparse
import datetime
import hashlib
import io
import json
import re
import sys
import zipfile

import release_scan as RS

HEALTH_NAMES = [
    re.compile(r"(?i)(?:^|/)(?:export|export_cda)\.xml$"),                                   # Apple Health
    re.compile(r"(?i)(?:^|/)apple_health_export(?:/|$)"),
    re.compile(r"(?i)(?:^|/)(?:physiological_cycles|sleeps|workouts|journal_entries)\.csv$"),  # WHOOP
    re.compile(r"(?i)(?:^|/)oura[\w-]*\.(?:csv|json)$"),
    re.compile(r"(?i)(?:^|/)(?:sleep|heart_rate|steps|resting_heart_rate|hrv)[-_][\w-]*\.(?:json|csv)$"),  # Fitbit
    re.compile(r"(?i)(?:^|/)(?:takeout/)?fitbit(?:/|$)"),
    re.compile(r"(?i)\.fit$"),                                                                # Garmin activity files
]
HEALTH_CONTENT = (b"<HealthData", b'<Record type="HK', b"<ClinicalDocument")
CODE_EXT = re.compile(r"(?i)\.(?:py|pyi|js|mjs|cjs|ts|tsx|jsx|ps1|psm1|cmd|bat|sh|md|html?|css|rs|go|java|cs)$")
CACHE_NAMES = [
    re.compile(r"(?:^|/)__pycache__(?:/|$)"), re.compile(r"(?i)\.py[co]$"),
    re.compile(r"(?:^|/)\.(?:pytest_cache|mypy_cache|ruff_cache|tox|nox|cache|parcel-cache|next|turbo)(?:/|$)"),
    re.compile(r"(?:^|/)node_modules/\.cache(?:/|$)"), re.compile(r"(?i)(?:^|/)(?:\.DS_Store|Thumbs\.db|desktop\.ini)$"),
    re.compile(r"(?i)(?:^|/)\.coverage(?:\.[\w-]+)?$"), re.compile(r"(?:^|/)htmlcov(?:/|$)"),
]
# Windows Sandbox's own built-in account: a fixed name, not a person's.
BUILT_IN_OK = ["C:\\Users\\WDAGUtilityAccount", "C:/Users/WDAGUtilityAccount", "WDAGUtilityAccount"]
TOKEN_NAMES = re.compile(r"(?i)(?:^|/)(?:token|tokens|auth|session|cookies?)(?:[._-][\w-]*)?\.(?:json|txt|dat)$|"
                         r"\.(?:token|cookie)$")


class _Prefixed(io.RawIOBase):
    """Gives back bytes already read, then the rest of the stream."""
    def __init__(self, head, rest):
        self.head, self.rest = head, rest

    def readable(self):
        return True

    def read(self, n=-1):
        if self.head:
            out, self.head = (self.head, b"") if n < 0 or n >= len(self.head) else (self.head[:n], self.head[n:])
            return out
        return self.rest.read(n)


class ZipScanner(RS.Scanner):
    def name(self, where):
        super().name(where)
        rel = where.replace("\\", "/")
        short = rel.split("!", 1)[-1]
        if any(rx.search(short) for rx in HEALTH_NAMES):
            self.hit(where, 0, "health export", "(by name)")
        if any(rx.search(short) for rx in CACHE_NAMES):
            self.hit(where, 0, "cache file", "(by name)")
        if TOKEN_NAMES.search(short):
            self.hit(where, 0, "token file", "(by name)")

    def content(self, where, f, depth):
        if isinstance(f, (bytes, bytearray)):
            f = io.BytesIO(f)
        head = f.read(65536)
        if not CODE_EXT.search(where) and any(m in head for m in HEALTH_CONTENT):
            self.hit(where, 0, "health export", "(health data inside)")
        super().content(where, _Prefixed(head, f), depth)


def entry_problems(infos):
    out, seen = [], set()
    for i in infos:
        n = i.filename
        low = n.lower()
        if n.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", n) or ".." in re.split(r"[\\/]", n):
            out.append((n, 0, "unsafe path", "(would unpack outside its folder)"))
        if low in seen:
            out.append((n, 0, "duplicate entry", "(the same name twice; which one unpacks is unclear)"))
        seen.add(low)
        if i.flag_bits & 0x1:
            out.append((n, 0, "encrypted entry", "(can't be checked)"))
    return out


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def check(path, allow=()):
    """-> dict with sha256, entries, findings, notes. Raises RS.ScanError when the zip can't be read."""
    if not zipfile.is_zipfile(path):
        raise RS.ScanError(f"{path} is not a zip")
    sha = sha256_of(path)
    with zipfile.ZipFile(path) as z:
        infos = z.infolist()
    entries = [{"name": i.filename, "size": i.file_size, "packed": i.compress_size,
                "modified": "%04d-%02d-%02d %02d:%02d" % i.date_time[:5], "dir": i.is_dir()} for i in infos]
    findings = entry_problems(infos)
    clean = [i for i in infos if not i.flag_bits & 0x1]
    s = ZipScanner((), list(allow) + BUILT_IN_OK)
    if len(clean) < len(infos):
        # Scan the readable entries one by one; encrypted ones are already reported.
        with zipfile.ZipFile(path) as z:
            for i in clean:
                s.name(i.filename)
                if not i.is_dir():
                    with z.open(i) as f:
                        s.content(i.filename, f, 0)
    elif any(not i.is_dir() for i in infos):
        with open(path, "rb") as f:
            s.zip_bytes("", f, 0)
    findings += s.hits
    return {"zip": path, "sha256": sha, "entries": entries, "findings": findings, "notes": s.notes,
            "checked": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")}


def render(res, quiet=False):
    files = [e for e in res["entries"] if not e["dir"]]
    out = [f"{res['zip']}", f"sha256 {res['sha256']}",
           f"{len(files)} files, {sum(e['size'] for e in files)} bytes unpacked"]
    if not quiet:
        for e in res["entries"]:
            if not e["dir"]:
                out.append(f"  {e['size']:>10}  {e['modified']}  {e['name']}")
    if res["findings"]:
        out.append(f"{len(res['findings'])} problem(s); take these out before release:")
        for where, line, kind, shown in res["findings"]:
            out.append(f"  {where}:{line}: {kind}: {shown}")
    else:
        out.append("clean: nothing that must not ship was found")
    for n in res["notes"]:
        out.append(f"note: {n}")
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="zip_check.py")
    ap.add_argument("zip")
    ap.add_argument("--allow", help="exact strings that are fine to ship, one per line")
    ap.add_argument("--json")
    ap.add_argument("--quiet", action="store_true", help="don't list every file")
    a = ap.parse_args(argv)
    try:
        allow = [w for w, _ in RS.load_words(a.allow)]
        res = check(a.zip, allow)
    except (RS.ScanError, OSError, zipfile.BadZipFile) as e:
        print(f"can't check: {e}")
        return 2
    print(render(res, a.quiet))
    if a.json:
        with open(a.json, "x", encoding="utf-8") as f:
            json.dump(dict(res, findings=[list(x) for x in res["findings"]]), f, indent=1)
    return 1 if res["findings"] else 0


if __name__ == "__main__":
    sys.exit(main())
