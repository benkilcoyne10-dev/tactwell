"""Hosting: only code is uploaded, and behind a hosting proxy nothing counts as "at this PC"."""
from __future__ import annotations

from types import SimpleNamespace

from basil.server import is_local_request
from scripts.weeny_deploy import stage


def test_the_upload_has_code_only(tmp_path) -> None:
    root, out = tmp_path / "repo", tmp_path / "out"
    for name in ("basil/app.py", "basil/__pycache__/x.pyc", "basil/.env", "hud/dist/index.html", "pyproject.toml", "README.md",
                 "LICENSE", "NOTICE.md", ".env", "data/basil.db", "config/ha_entities.json"):
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text("x", encoding="utf-8")
    assert stage(out, root) == ["LICENSE", "NOTICE.md", "README.md", "basil/app.py", "hud/dist/index.html", "pyproject.toml",
                                "weeny-build.sh", "weeny-start.sh"]
    start = (out / "weeny-start.sh").read_bytes()
    assert b"\r" not in start and b"BASIL_BEHIND_PROXY=1" in start and b"BASIL_API_TOKEN" in start


def test_behind_a_proxy_the_token_is_never_skipped(monkeypatch) -> None:
    request = SimpleNamespace(remote="127.0.0.1", headers={"Host": "localhost:8765"}, method="GET", version=(1, 1))
    monkeypatch.delenv("BASIL_BEHIND_PROXY", raising=False)
    assert is_local_request(request)
    monkeypatch.setenv("BASIL_BEHIND_PROXY", "1")
    assert not is_local_request(request)
