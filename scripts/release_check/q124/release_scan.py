"""Scan a release zip or folder for personal data and secrets before it goes out (queue Q106).

    python release_scan.py dist/release.zip
    python release_scan.py dist/release-folder --deny ~/private/deny-words.txt [--allow allow.txt]

Prints one line per hit: file, line, kind, and the match masked (never the value itself). Exit code 1 on any hit,
0 when clean, 2 when the scan itself could not run. Nothing is unpacked to disk and nothing leaves the PC.

The deny file holds extra words (your name, street, employer...), one per line. It must live outside what you
scan; if it is found inside the release, that alone is a hit. Standard library only.
"""
from __future__ import annotations

import argparse
import codecs
import io
import itertools
import os
import re
import stat
import sys
import zipfile
from zlib import error as zlib_error

# BEGIN NAME
NAME = "Tactwell"
# END NAME

MAX_FILE = 20 * 1024 ** 2          # files are read in pieces this big; every byte is scanned, however big
MAX_INNER_ZIP = 512 * 1024 ** 2    # a zip inside the release is read into memory up to this size
OVERLAP = 1024                     # a line longer than one piece is scanned with this much overlap
CONFIG_EXT = (".ini", ".cfg", ".conf", ".toml", ".env", ".sh", ".bash", ".zsh", ".ps1", ".bat", ".cmd",
              ".properties", ".yaml", ".yml", ".txt", "")
MAX_ZIP_TOTAL = 4 * 1024 ** 3
MAX_ENTRIES = 200000
MAX_DEPTH = 2                      # a zip inside the release is scanned too, one level down

PATTERNS = [
    ("private key", re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |ENCRYPTED |PGP )?PRIVATE KEY(?: BLOCK)?-----")),
    ("API key", re.compile(r"\bsk-ant-[A-Za-z0-9_\-]{20,}")),
    ("API key", re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9]{20,}")),
    ("AWS key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("GitHub token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{40,})")),
    ("Slack token", re.compile(r"\bxox[abposr]-[A-Za-z0-9-]{10,}")),
    ("Google key", re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b")),
    ("Twilio id", re.compile(r"\b(?:AC|SK)[0-9a-f]{32}\b")),
    ("JWT", re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}")),
    ("secret value", re.compile(r"(?i)\b(?:api[_-]?key|secret|token|password|passwd|auth)[\w-]*\s*[:=]\s*"
                                r"['\"]([^'\"\s]{8,})['\"]")),
    ("email", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}\b")),
    ("phone", re.compile(r"(?<![\w.])(?:\+?1[ .-]?)?\(?\b[2-9]\d{2}\)?[ .-]\d{3}[ .-]\d{4}\b(?![\w.])")),
    ("phone", re.compile(r"(?<![\w.])\+(?:[2-9]\d{0,2})[ .-]?\d{2,4}(?:[ .-]?\d{2,4}){2,4}\b")),
    ("secret value", re.compile(r"(?i)^\s*(?:export\s+|set\s+|\$env:)?[\w.-]*(?:api[_-]?key|secret|token|password|"
                                r"passwd|pwd)[\w.-]*\s*[:=]\s*([^'\"\s#;]{8,})\s*(?:[#;].*)?$"), "unquoted"),
    ("street address", re.compile(r"\b\d{1,6}\s+(?:[NSEW]\.?\s+)?(?:[A-Z][a-z]+\s+){1,3}"
                                  r"(?:St|Street|Ave|Avenue|Rd|Road|Blvd|Boulevard|Dr|Drive|Ln|Lane|Ct|Court|Way|"
                                  r"Pl|Place|Ter|Terrace|Cir|Circle|Pkwy|Parkway|Hwy|Highway)\b\.?")),
    ("home path", re.compile(r"(?i)(?:\b[A-Z]:[\\/]{1,2}Users[\\/]{1,2}|/home/|/Users/)([A-Za-z0-9._-]+)")),
]
PATTERNS = [p if len(p) == 3 else (*p, None) for p in PATTERNS]   # third item: "unquoted" = config files only
# Values that are plainly made up or generic are not hits.
SAFE_EMAIL = re.compile(r"(?i)@(?:example\.(?:com|org|net)|[\w.-]+\.(?:invalid|example|test|localhost))$|"
                        r"^(?:noreply|no-reply|git|user|you|name)@")
SAFE_HOME = {"user", "username", "you", "name", "me", "runner", "<user>", "yourname", "example", "shared", "public",
             "default", "all users", "%username%", "$user", "${user}"}
PLACEHOLDER = re.compile(r"(?i)^(?:x+|\*+|\.+|<[^>]*>|\$\{?\w+\}?|%\w+%|your[-_\w]*|change[-_]?me|example[\w-]*|"
                         r"placeholder|dummy|test[\w-]*|fake[\w-]*|redacted|none|null|todo)$")

BAD_NAMES = [
    ("env file", re.compile(r"(?i)(?:^|/)\.env(?:\.[\w-]+)?$"), re.compile(r"(?i)\.(?:example|sample|template|dist)$")),
    ("git folder", re.compile(r"(?i)(?:^|/)\.git(?:/|$)"), None),
    ("database file", re.compile(r"(?i)\.(?:db|sqlite|sqlite3|db3|mdb|accdb)(?:-wal|-shm|-journal)?$"), None),
    ("key file", re.compile(r"(?i)(?:\.(?:pem|key|p12|pfx|keystore|jks)|(?:^|/)id_(?:rsa|dsa|ecdsa|ed25519))$"),
     re.compile(r"(?i)\.pub$")),
    ("credentials file", re.compile(r"(?i)(?:^|/)(?:\.npmrc|\.pypirc|\.netrc|credentials(?:\.json)?|"
                                    r"\.aws/credentials|secrets?\.(?:json|ya?ml|toml))$"), None),
    ("history file", re.compile(r"(?i)(?:^|/)\.(?:bash|zsh|python|node_repl|psql|mysql)_history$"), None),
]


class ScanError(Exception):
    pass


def mask(value):
    """'abcdef123456' -> 'a***6 (12 chars)'. Short values show nothing."""
    v = value.strip()
    if len(v) <= 6:
        return f"*** ({len(v)} chars)"
    return f"{v[0]}***{v[-1]} ({len(v)} chars)"


def load_words(path):
    if not path:
        return []
    with open(path, encoding="utf-8-sig") as f:
        words = [w.strip() for w in f if w.strip() and not w.lstrip().startswith("#")]
    return [(w, re.compile(r"(?i)(?<![A-Za-z0-9])" + re.escape(w) + r"(?![A-Za-z0-9])")) for w in words]


def _safe(kind, text, group):
    if kind == "email":
        return bool(SAFE_EMAIL.search(text))
    if kind == "phone":
        digits = re.sub(r"\D", "", text)
        return digits[-7:-4] == "555" and digits[-4:-2] == "01"     # 555-0100 to 555-0199 are fictional
    if kind == "home path":
        return group.lower() in SAFE_HOME
    if kind == "secret value":
        return bool(PLACEHOLDER.match(group))
    return False


def scan_text(text, deny, allow, config=False):
    """-> [(line number, kind, masked)]. allow holds whole values: a hit is let through only when its match, or
    the secret part of it, is exactly one of them. config turns on the bare-value secret check."""
    hits = []
    for n, line in enumerate(text.splitlines(), 1):
        for kind, rx, only in PATTERNS:
            if only == "unquoted" and not config:
                continue
            for m in rx.finditer(line):
                val = m.group(0)
                grp = m.group(1) if rx.groups else val
                if _safe(kind, val, grp) or val.strip() in allow or grp in allow:
                    continue
                hits.append((n, kind, mask(val)))
        for word, rx in deny:
            if rx.search(line):
                hits.append((n, "deny word", f"*** ({len(word)} chars)"))
    return hits


PRINTABLE = re.compile(rb"[\x20-\x7e]{8,}")


def _is_config(where):
    base = where.replace("\\", "/").rsplit("/", 1)[-1].rsplit("!", 1)[-1].lower()
    ext = os.path.splitext(base)[1] if not base.startswith(".") or base.count(".") > 1 else ""
    return ext in CONFIG_EXT or base.startswith(".env")


class Scanner:
    def __init__(self, deny=(), allow=(), deny_path=None):
        self.deny, self.allow = list(deny), {a for a in allow if a}
        self.deny_base = os.path.basename(deny_path) if deny_path else None
        self.hits, self.notes, self.files = [], [], 0

    def hit(self, where, line, kind, shown):
        self.hits.append((where, line, kind, shown))

    def name(self, where):
        rel = where.replace("\\", "/")
        for kind, rx, ok in BAD_NAMES:
            if rx.search(rel) and not (ok and ok.search(rel)):
                self.hit(where, 0, kind, "(by name)")
        if self.deny_base and rel.rsplit("/", 1)[-1] == self.deny_base:
            self.hit(where, 0, "deny file shipped", "(the deny list itself is in the release)")
        for word, rx in self.deny:
            if rx.search(rel):
                self.hit(where, 0, "deny word in file name", f"*** ({len(word)} chars)")

    def content(self, where, f, depth):
        """Scan one file from an open binary file object (or bytes, as Q106 took), piece by piece, to its end."""
        if isinstance(f, (bytes, bytearray)):
            f = io.BytesIO(f)
        self.files += 1
        head = f.read(8192)
        if head[:4] == b"PK\x03\x04":
            if depth >= MAX_DEPTH:
                self.hit(where, 0, "zip too deep", "(not scanned; unpack it and scan the inside)")
                return
            data = head + f.read(MAX_INNER_ZIP + 1 - len(head))
            if len(data) > MAX_INNER_ZIP:
                raise ScanError(f"{where}: an inner zip over {MAX_INNER_ZIP // 1024 ** 2} MB; unpack it and scan it")
            self.zip_bytes(where, data, depth + 1)
            return
        if head.startswith(b"SQLite format 3\0"):
            self.hit(where, 0, "database file", "(SQLite content)")
            return
        pieces = itertools.chain([head], iter(lambda: f.read(MAX_FILE), b""))
        seen = set()
        if head.startswith((b"\xff\xfe", b"\xfe\xff")):
            self._text(where, pieces, "utf-16", seen)
        elif b"\0" in head:
            self._binary(where, pieces, seen)
        else:
            self._text(where, pieces, "utf-8", seen)

    def _report(self, where, text, line0, seen, config):
        for line, kind, shown in scan_text(text, self.deny, self.allow, config):
            key = (line + line0 if line0 >= 0 else 0, kind, shown)
            if key not in seen:
                seen.add(key)
                self.hit(where, *key)

    def _text(self, where, pieces, enc, seen):
        dec = codecs.getincrementaldecoder(enc)(errors="replace")
        config, carry, line0 = _is_config(where), "", 0
        for piece in pieces:
            text = carry + dec.decode(piece)
            cut = text.rfind("\n")
            if cut < 0:
                if len(text) > MAX_FILE:            # one line longer than a piece: scan it, keep an overlap
                    self._report(where, text, line0, seen, config)
                    carry = text[-OVERLAP:]
                else:
                    carry = text
                continue
            body, carry = text[:cut + 1], text[cut + 1:]
            self._report(where, body, line0, seen, config)
            line0 += len(body.splitlines())
        tail = carry + dec.decode(b"", final=True)
        if tail:
            self._report(where, tail, line0, seen, config)

    def _binary(self, where, pieces, seen):
        """Binary files: the readable runs of 8 or more characters are scanned, reported as line 0."""
        carry = b""
        for piece in pieces:
            data = carry + piece
            runs = PRINTABLE.findall(data)
            m = re.search(rb"[\x20-\x7e]+$", data)
            carry = m.group(0)[-OVERLAP:] if m else b""
            if runs:
                self._report(where, "\n".join(r.decode("ascii") for r in runs), -1, seen, False)

    def folder(self, root):
        for dp, dn, fn in os.walk(root, followlinks=False):
            dn.sort()
            for d in list(dn):
                p = os.path.join(dp, d)
                rel = os.path.relpath(p, root)
                if os.path.islink(p):
                    self.hit(rel, 0, "link", "(a folder link inside the release)")
                    dn.remove(d)
                elif d.lower() == ".git":
                    self.hit(rel, 0, "git folder", "(by name)")
                    dn.remove(d)
            for f in sorted(fn):
                p = os.path.join(dp, f)
                rel = os.path.relpath(p, root)
                self.name(rel)
                if os.path.islink(p):
                    self.hit(rel, 0, "link", "(a file link inside the release)")
                    continue
                with open(p, "rb") as fh:
                    self.content(rel, fh, 0)

    def zip_bytes(self, where, data, depth):
        try:
            z = zipfile.ZipFile(io.BytesIO(data) if isinstance(data, bytes) else data)
        except (zipfile.BadZipFile, OSError) as e:
            raise ScanError(f"{where}: not a readable zip ({e})")
        with z:
            infos = z.infolist()
            if len(infos) > MAX_ENTRIES or sum(i.file_size for i in infos) > MAX_ZIP_TOTAL:
                raise ScanError(f"{where}: too large to scan safely")
            for i in infos:
                inner = f"{where}!{i.filename}" if where else i.filename
                if stat.S_ISLNK((i.external_attr >> 16) & 0xFFFF):
                    self.hit(inner, 0, "link", "(a link inside the zip)")
                    continue
                self.name(i.filename if not where else inner.split("!", 1)[1])
                if i.is_dir():
                    continue
                try:
                    with z.open(i) as f:
                        self.content(inner, f, depth)
                except (zipfile.BadZipFile, EOFError, RuntimeError, NotImplementedError, zlib_error) as e:
                    raise ScanError(f"{inner}: could not be read ({e})")

    def run(self, target):
        if os.path.isdir(target):
            self.folder(target)
        elif zipfile.is_zipfile(target):
            with open(target, "rb") as f:
                self.zip_bytes("", f, 0)
        else:
            raise ScanError(f"{target} is not a folder or a zip")
        if self.files == 0:
            raise ScanError("nothing to scan: the release is empty")
        return self.hits


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("target", help="release zip or folder")
    ap.add_argument("--deny", help="your private list of extra words; keep it outside the release")
    ap.add_argument("--allow", help="a file of exact strings that are fine to ship (one per line)")
    a = ap.parse_args(argv)
    try:
        deny = load_words(a.deny)
        allow = [w for w, _ in load_words(a.allow)]
        if a.deny and os.path.isdir(a.target):
            inside = os.path.commonpath([os.path.abspath(a.deny), os.path.abspath(a.target)])
            if inside == os.path.abspath(a.target):
                print("note: the deny file is inside the folder you are scanning; it will be reported",
                      file=sys.stderr)
        s = Scanner(deny, allow, a.deny)
        hits = s.run(a.target)
    except (ScanError, OSError) as e:
        print(f"could not scan: {e}", file=sys.stderr)
        return 2
    for where, line, kind, shown in hits:
        print(f"{where}:{line}: {kind}: {shown}")
    for n in s.notes:
        print(f"note: {n}")
    print(f"{s.files} files scanned, {len(hits)} hits" + ("" if hits else ", clean"))
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main())
