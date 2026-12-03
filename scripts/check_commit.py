"""The commit check (.githooks): stops a secret, personal data or a huge file from going into the repository.

It reads what is staged, in any encoding and under any file name, tests included. Besides the shapes of keys and
tokens it looks for this PC's real values (the secret settings in .env), and never prints one.
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

MAX_BYTES = 10 * 1024 * 1024
BLOCKED = re.compile(
    r"(?i)(?:^|/)\.env(?!\.example$)[^/]*$|(?:^|/)env\.bak$|^data[^/]*/(?!\.gitkeep$)|^models/|"
    r"\.(?:jks|keystore|pem|p12|pfx|db|db-wal|db-shm|sqlite3?)$|^config/(?:google_credentials|mcp|ha_entities)\.json$|"
    r"(?:^|/)local\.properties$|emergency[ _-]?kit|(?:^|/)client_secret[^/]*\.json$|(?:^|/)[^/]*(?:token|credentials)"
    r"[^/]*\.json$|(?:^|/)secrets\.ya?ml$|(?:^|/)push_vapid")
SETTING = (r"(?:BASIL_API_TOKEN|ANTHROPIC_API_KEY|HA_TOKEN|ELEVENLABS_API_KEY|SPOTIFY_CLIENT_SECRET|GARMIN_PASSWORD|"
           r"MQTT_PASSWORD|BASIL_PIN_HASH|FRIGATE_RTSP_PASSWORD|COURSE_CALENDAR_URL)")
SHAPES = re.compile(
    r"sk-ant-[A-Za-z0-9_-]{20,}|\bsk-[A-Za-z0-9]{32,}|AIza[0-9A-Za-z_-]{35}|xox[abp]-[0-9A-Za-z-]{20,}|"
    r"gh[pos]_[A-Za-z0-9]{36}|github_pat_[A-Za-z0-9_]{40,}|GOCSPX-[A-Za-z0-9_-]{20,}|\bsk_[a-f0-9]{32,}|"
    r"\b1//0[A-Za-z0-9_-]{30,}|tskey-[a-z]+-[A-Za-z0-9-]{16,}|\bbdk_[A-Za-z0-9_-]{30,}|"
    r"eyJ[A-Za-z0-9_-]{20,}\.eyJ[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{20,}|"
    r"-----BEGIN (?:[A-Z]+ )*PRIVATE KEY-----(?:\\n|\s)+[A-Za-z0-9+/=]{40,}|"
    r"(?:/fcm/send/|/wpush/v\d/)[A-Za-z0-9_:-]{60,}|[?&](?:token|ticket)=[A-Za-z0-9_~.-]{32,}|"
    r"(?i:xi-api-key)\W{1,6}[a-f0-9]{32}\b|"
    r"(?m:^[ \t]*(?:export[ \t]+)?" + SETTING + r"[ \t]*=[ \t]*[\"']?(?![<{$])[A-Za-z0-9_+/=.$:-]{16,})")
# a made-up key in a test says so itself, or is one character over and over
FAKE = re.compile(r"(?i)fake|test|example|dummy|not.?a.?real|sample|placeholder|(.)\1{9,}")
SECRET_NAME = re.compile(r"(?:^|_)(?:api_?key|key|token|secret|password|pass|pin_hash|hash)(?:_|$)|_URL$", re.I)


def git(root: Path | None, *args: str) -> bytes:
    return subprocess.run(["git", *args], cwd=root, capture_output=True, check=True, stdin=subprocess.DEVNULL).stdout


def real_values(root: Path) -> list[tuple[str, str]]:
    """(name, value) for each secret setting on this PC. A web address counts only when it carries a key."""
    out: list[tuple[str, str]] = []
    env = root / ".env"
    if not env.is_file():
        return out
    for line in env.read_text(encoding="utf-8", errors="replace").splitlines():
        name, eq, value = line.strip().partition("=")
        name, value = name.removeprefix("export ").strip(), value.strip().strip("\"'")
        if not eq or name.startswith("#") or len(value) < 8 or not SECRET_NAME.search(name):
            continue
        if name.upper().endswith("_URL") and not re.search(r"(?i)token|key=|secret|\.ics", value):
            continue
        out.append((name, value))
    return out


def texts(blob: bytes) -> list[str]:
    """The file as text, every way it could be read: PowerShell's ``>`` writes UTF-16."""
    if blob[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return [blob.decode("utf-16", errors="replace")]
    out = [blob.decode("utf-8", errors="replace")]
    if b"\x00" in blob:
        out += [blob.decode("utf-16-le", errors="replace"), blob[1:].decode("utf-16-le", errors="replace")]
    return out


def problems(path: str, blob: bytes, values: list[tuple[str, str]]) -> list[str]:
    found: list[str] = []
    if BLOCKED.search(path):
        found.append(f"blocked (secret or personal file): {path}")
    if len(blob) > MAX_BYTES:
        return [*found, f"blocked (over 10 MB): {path}"]
    read = texts(blob)
    for name, value in values:
        if any(value in t for t in read):
            found.append(f"blocked (holds this PC's {name}): {path}")
    in_tests = path.startswith(("tests/", "hud/tests/"))
    if any(not (in_tests and FAKE.search(m.group(0))) for t in read for m in SHAPES.finditer(t)):
        found.append(f"blocked (looks like a key or token): {path}")
    return found


def main() -> int:
    # a file name like café.txt reads the same whatever this PC's code page is
    sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
    root = Path(git(None, "rev-parse", "--show-toplevel").decode().strip())
    names = git(root, "diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z").split(b"\x00")
    values = real_values(root)
    found: list[str] = []
    for raw in filter(None, names):
        path = raw.decode("utf-8", errors="surrogateescape")
        found += problems(path, git(root, "cat-file", "blob", f":{path}"), values)
    for line in found:
        print(line, file=sys.stderr)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
