"""The code that gets published names no real person, no particular game and no real mail domain."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FOLDERS = ("basil", "hud/src", "hud/tests", "scripts", "tests", "installer", "evals", "beta", "config", "samples")
SUFFIXES = {".py", ".ts", ".tsx", ".js", ".mjs", ".md", ".json", ".jsonl", ".ps1", ".cmd", ".sh", ".sql", ".java",
            ".html", ".csv", ".yaml", ".yml", ".toml", ".css"}
NOT_PUBLISHED = {"BACKLOG.md", "CHANGELOG_AUTO.md", "RESEARCH_LOG.md", "overnight_prompt.md", "test_second_person.py"}
NAME = re.compile(r"(?:(?<![A-Za-z])|(?<=\\n))(?:%s|%s|%s)(?:s(?=_))?(?![A-Za-z])" % ("b" + "en", "B" + "en", "B" + "EN"))
GAME = re.compile("pioneer" + "game|arc " + "raiders", re.I)
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,})")
MADE_UP = re.compile(r"(^|\.)(example(\.(com|org|net|edu))?|test|invalid|localhost|local)$|\.(png|js|css|py|md|json)$")


def published():
    paths = [p for p in ROOT.glob("*") if p.is_file() and (p.suffix in SUFFIXES or p.name == ".gitignore")]
    for folder in FOLDERS:
        paths += [p for p in (ROOT / folder).rglob("*") if p.is_file() and p.suffix in SUFFIXES]
    return [p for p in paths if p.name not in NOT_PUBLISHED and "__pycache__" not in p.parts]


def hits(pattern):
    found = []
    for path in published():
        for n, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            if pattern.search(line):
                found.append(f"{path.relative_to(ROOT).as_posix()}:{n}")
    return found


def test_no_owner_name_or_game():
    assert len(published()) > 500
    assert [p.name for p in published() if NAME.search(p.stem.replace("_", " ").replace("-", " "))] == []
    assert hits(NAME) == []
    assert hits(GAME) == []


def test_example_emails_use_made_up_domains():
    found = []
    for path in published():
        if path.name == "package-lock.json" or "tests" in path.relative_to(ROOT).parts:
            continue    # test fixtures need realistic look-alike addresses
        for m in EMAIL.finditer(path.read_text(encoding="utf-8", errors="replace")):
            if not MADE_UP.search(m[1].lower()):
                found.append(f"{path.relative_to(ROOT).as_posix()}: {m[1]}")
    assert found == []


# The first owner's PC name, stored only as hashes so this test doesn't publish it: as a word in capitals or title
# case, or as a tailnet host. Text about "this PC" or the machine's own hostname (socket.gethostname()) is fine.
PC_NAME_SHA256 = {"b5a2c96250612366"}
WORD = re.compile(r"[A-Za-z][A-Za-z0-9-]*")


def _sha(word):
    import hashlib
    return hashlib.sha256(word.lower().encode()).hexdigest()[:16]


def test_no_pc_name():
    found = []
    for path in published():
        for n, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            for m in WORD.finditer(line):
                w = m[0]
                named = w.isupper() or w.istitle() or line[m.end():m.end() + 5] == ".tail"
                if named and _sha(w) in PC_NAME_SHA256:
                    found.append(f"{path.relative_to(ROOT).as_posix()}:{n}")
    assert found == []
