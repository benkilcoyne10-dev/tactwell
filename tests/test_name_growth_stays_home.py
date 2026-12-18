"""New watchers stay home on a public install: the owner's GitHub numbers, his mail bridge and silent learning
start on the owner's own install only."""
from pathlib import Path
from typing import Any

from basil.app import BasilApp
from tests.test_generic import settings_for


async def started_services(tmp_path: Path, monkeypatch: Any, owner: bool) -> set[str]:
    app = BasilApp(settings_for(tmp_path), background=False, mcp_config={})
    names: set[str] = set()
    monkeypatch.setattr(app, "_begin", lambda start: names.add(type(getattr(start, "__self__", start)).__name__))
    app.generic = not owner
    app.background = True  # the start path a real install takes; every service is only recorded, none runs
    await app.start()
    await app.stop()
    return names


async def test_a_public_install_starts_neither_the_mail_bridge_nor_silent_learning(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    public = await started_services(tmp_path / "public", monkeypatch, owner=False)
    assert "Reminders" in public or len(public) > 20  # the ordinary services did start
    assert not {"Bridge", "SilentLearning", "NameGrowth"} & public
    owner = await started_services(tmp_path / "owner", monkeypatch, owner=True)
    assert {"Bridge", "SilentLearning"} <= owner


def test_github_numbers_only_on_the_owners_real_house(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    app = BasilApp(settings_for(tmp_path), background=False, mcp_config={})
    assert app.generic and not app.watches_github()  # a public install, simulated house
    monkeypatch.setattr(type(app.hardware), "simulated", property(lambda self: False))
    assert not app.watches_github()  # a public install with a real house
    app.generic = False
    assert app.watches_github()  # the owner's own
