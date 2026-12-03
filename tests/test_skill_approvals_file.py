"""A damaged approvals file is never saved over."""
from __future__ import annotations

import pytest

from basil.skills.manager import SkillManager
from basil.skills.registry import ToolRegistry


def test_a_cut_off_file_is_left_for_owner(tmp_path, bus) -> None:  # type: ignore[no-untyped-def]
    manager = SkillManager(tmp_path, ToolRegistry(), bus)
    manager._save_approvals({"a": {"sha256": "1"}})
    assert manager._load_approvals() == {"a": {"sha256": "1"}} and not list(tmp_path.glob("*.tmp"))
    cut = manager.approvals_path.read_text(encoding="utf-8")[:7]
    manager.approvals_path.write_text(cut, encoding="utf-8")
    assert manager._load_approvals() == {}
    with pytest.raises(ValueError, match="damaged"):
        manager._save_approvals({"b": {"sha256": "2"}})
    assert manager.approvals_path.read_text(encoding="utf-8") == cut
