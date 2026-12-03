"""The commit check catches this project's secrets however they're saved (security review, SR21)."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "check_commit.py"
VALUE = "zz-made-up-" + "value-9f8e7d6c5b4a"  # stands for a real setting in this scratch repository


def git(repo: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, stdin=subprocess.DEVNULL)


def check(tmp_path: Path, name: str, content: bytes) -> subprocess.CompletedProcess:
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q")
    (repo / ".env").write_text("\n".join([f"BASIL_API_TOKEN={VALUE}", "PLAIN_SETTING=hello-there", ""]),
                               encoding="utf-8")
    path = repo / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    git(repo, "add", "-f", name)
    return subprocess.run([sys.executable, "-I", str(SCRIPT)], cwd=repo, capture_output=True, text=True,
                          encoding="utf-8", stdin=subprocess.DEVNULL)


KEY = "sk_" + "4b7c9d2e1f" * 4
REFRESH = "1//0" + "Ab3xQ9kLm2" * 4


@pytest.mark.parametrize("name,content", [
    ("notes.txt", VALUE.encode()),
    ("notes.txt", f"token {VALUE}".encode("utf-16")),  # PowerShell's > writes this
    ("blob.bin", b"\x00\x01" + VALUE.encode()),
    ("café.txt", VALUE.encode()),
    ("tests/test_x.py", VALUE.encode()),
    ("a.py", f"KEY = '{KEY}'".encode()),
    ("a.json", f'{{"refresh": "{REFRESH}"}}'.encode()),
    ("run.sh", ("HA_TOKEN=" + "q7W3" * 8).encode()),
    ("tests/test_y.py", f"KEY = '{KEY}'".encode()),
    (".env.bak", b"x"),
    (".env - Copy", b"x"),
    ("home.db", b"x"),
    ("Home Assistant emergency kit.txt", b"x"),
])
def test_a_secret_is_stopped(tmp_path: Path, name: str, content: bytes) -> None:
    done = check(tmp_path, name, content)
    assert done.returncode == 1, done.stderr
    if not name.isascii():
        assert name in done.stderr
    assert VALUE not in done.stderr and KEY not in done.stderr  # it never prints one


@pytest.mark.parametrize("name,content", [
    (".env.example", b"BASIL_API_TOKEN=\nANTHROPIC_API_KEY=<your key>\n"),
    ("a.py", b"token = settings.api_token  # hello-there"),
    ("tests/test_x.py", ("KEY = 'sk-ant-" + "fake-" * 6 + "'").encode()),
])
def test_ordinary_files_pass(tmp_path: Path, name: str, content: bytes) -> None:
    done = check(tmp_path, name, content)
    assert done.returncode == 0, done.stderr
