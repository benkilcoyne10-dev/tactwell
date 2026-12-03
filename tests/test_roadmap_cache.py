"""The changelog and backlog are parsed once until they change (research/audit-2026-11-30.md, P1)."""

from __future__ import annotations

from datetime import datetime

from basil import roadmap
from basil.roadmap import Roadmap

ENTRY = "### 2026-11-30 0{n}:00 · BUILD · Thing {n} (1-thing-{n}) · shipped\nIt works.\n\n- Files: basil/x.py\n"
BACKLOG = "## 1. Now\n- [ ] **Thing 1**: about the user. {S, NOW}\n"


class Db:
    def get_setting(self, key, default=None):  # type: ignore[no-untyped-def]
        return default


def test_unchanged_files_are_parsed_once_and_a_change_is_seen(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    backlog, log = tmp_path / "BACKLOG.md", tmp_path / "CHANGELOG_AUTO.md"
    backlog.write_text(BACKLOG, encoding="utf-8")
    log.write_text(ENTRY.format(n=1), encoding="utf-8")
    calls = {"runs": 0, "backlog": 0}

    def counted(name, real):  # type: ignore[no-untyped-def]
        def parse(text):  # type: ignore[no-untyped-def]
            calls[name] += 1
            return real(text)
        return parse

    monkeypatch.setattr(roadmap, "parse_runs", counted("runs", roadmap.parse_runs))
    monkeypatch.setattr(roadmap, "parse", counted("backlog", roadmap.parse))
    page = Roadmap(backlog, Db())
    now = datetime(2026, 11, 30, 3, 0)
    for _ in range(3):
        assert [r["id"] for r in page.runs()] == ["1-thing-1"]
        page.overnight(now)
        page.nights()
        first = page.snapshot()
    assert calls == {"runs": 1, "backlog": 1}
    # what a caller changes never reaches the cache
    page.runs()[0]["summary"] = "changed"
    first["sections"][0]["items"][0]["desc"] = "changed"
    assert page.runs()[0]["summary"] == "It works."
    assert page.snapshot()["sections"][0]["items"][0]["desc"] != "changed"
    log.write_text(ENTRY.format(n=2) + "\n" + ENTRY.format(n=1), encoding="utf-8")
    assert [r["id"] for r in page.runs()] == ["1-thing-2", "1-thing-1"] and calls["runs"] == 2
    log.unlink()
    assert page.runs() == []
