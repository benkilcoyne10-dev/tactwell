"""Skills can't change after approval: Basil switches an edited skill off (its hash no longer matches) and
Garlic's sweep tells the user which ones."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from basil.cos.securitywatch import check_skills


def _approve(d: Path, name: str, code: str) -> None:
    (d / f"{name}.py").write_text(code, encoding="utf-8")
    path = d / ".approvals.json"
    data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    data[name] = {"sha256": hashlib.sha256(code.encode()).hexdigest(), "by": "owner", "at": 0}
    path.write_text(json.dumps(data), encoding="utf-8")


def test_unchanged_and_changed(tmp_path: Path) -> None:
    assert check_skills(None)["status"] == "unknown"
    assert check_skills(tmp_path)["status"] == "ok"  # nothing approved yet
    _approve(tmp_path, "plate_math", "x = 1\n")
    _approve(tmp_path, "pace", "y = 2\n")
    out = check_skills(tmp_path)
    assert out["status"] == "ok" and "All 2 approved skills" in out["detail"]
    (tmp_path / "pace.py").write_text("y = 2\nimport os\n", encoding="utf-8")  # edited after approval
    out = check_skills(tmp_path)
    assert out["status"] == "warn" and out["key"] == "skills:changed:pace" and "pace changed" in out["detail"]
    (tmp_path / "pace.py").unlink()  # deleted: gone from the registry, nothing to warn about
    assert check_skills(tmp_path)["status"] == "ok"
    (tmp_path / ".approvals.json").write_text("{not json", encoding="utf-8")
    assert check_skills(tmp_path)["key"] == "skills:unreadable"


def test_the_manager_only_trusts_a_matching_hash() -> None:
    manager_src = (Path(__file__).resolve().parents[1] / "basil" / "skills" / "manager.py").read_text(encoding="utf-8")
    assert 'approval.get("sha256") == digest' in manager_src  # approved only while the file's hash matches
