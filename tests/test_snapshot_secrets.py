"""Secret scan before each snapshot: a rollback zip never carries a credential off the PC.

Fake keys are assembled at runtime so this file itself never looks like it holds one."""
from __future__ import annotations

import zipfile

from scripts import snapshot as snap

FAKE_ANT = "sk-" + "ant-" + "api03-" + "A" * 40
FAKE_REFRESH = '"refresh' + '_token": "' + "1/" + "x" * 40 + '"'
FAKE_GOOGLE = "1/" + "/0" + "g" * 40


def tree(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    (root / "basil").mkdir(parents=True)
    (root / "basil" / "ok.py").write_text("def refresh(refresh_token: str):\n    return refresh_token\n", encoding="utf-8")
    (root / "basil" / "leak.py").write_text(f"KEY = '{FAKE_ANT}'\n", encoding="utf-8")
    (root / "basil" / "cache.json").write_text("{" + FAKE_REFRESH + "}", encoding="utf-8")
    (root / "basil" / "notes.md").write_text("token is tok-SUPERSECRET-123 here", encoding="utf-8")
    (root / "basil" / "g.txt").write_text(FAKE_GOOGLE, encoding="utf-8")
    (root / ".env").write_text('OTHER=1\nBASIL_API_TOKEN="tok-SUPERSECRET-123"\n', encoding="utf-8")
    monkeypatch.setattr(snap, "ROOT", root)
    monkeypatch.setattr(snap, "OUT", root / "data" / "snapshots")
    monkeypatch.setattr(snap, "TREES", ["basil"])
    monkeypatch.setattr(snap, "FILES", [])
    monkeypatch.delenv("BASIL_API_TOKEN", raising=False)
    return root


def test_scan_names_each_kind(tmp_path, monkeypatch):
    root = tree(tmp_path, monkeypatch)
    assert snap.api_token() == "tok-SUPERSECRET-123"
    kept, refused = snap.scan(snap.members(), snap.api_token())
    assert [p.name for p in kept] == ["ok.py"]  # the word refresh_token in code is fine
    assert {p.name: why for p, why in refused} == {
        "leak.py": "an Anthropic API key", "cache.json": "a refresh token", "notes.md": "the API token",
        "g.txt": "a Google refresh token"}
    assert root / ".env" not in kept


def test_snapshot_refuses_and_prints_without_the_secret(tmp_path, monkeypatch, capsys):
    tree(tmp_path, monkeypatch)
    path = snap.snapshot("test")
    out = capsys.readouterr().out
    assert "refused (holds an Anthropic API key): basil/leak.py" in out
    assert "SUPERSECRET" not in out and FAKE_ANT not in out  # names the file, never the value
    with zipfile.ZipFile(path) as z:
        assert z.namelist() == ["basil/ok.py"]
        assert all(b"SUPERSECRET" not in z.read(n) for n in z.namelist())


def test_short_or_missing_token_matches_nothing(tmp_path):
    f = tmp_path / "a.txt"
    f.write_text("abc", encoding="utf-8")
    assert snap.secret_in(f, "abc") == ""  # too short to be the token
    assert snap.secret_in(tmp_path / "missing.txt", "x" * 20) == ""
