"""Updated-ago stamps and pull to refresh: cards say how fresh their data is; pulling down reloads them.

Text and pull thresholds are unit-tested in hud/tests/fresh.test.ts; this pins the wiring."""
from __future__ import annotations

from pathlib import Path

C = Path(__file__).resolve().parent.parent / "hud" / "src" / "components"


def test_use_data_tracks_when_and_listens_for_refresh() -> None:
    src = (C / "useData.ts").read_text(encoding="utf-8")
    assert 'export const REFRESH_EVENT = "basil:refresh"' in src
    assert "window.addEventListener(REFRESH_EVENT, onRefresh)" in src
    assert "return { data, error, reload, updatedAt }" in src
    assert "basil.swr.at:" in src  # cached data on a reopened phone still knows its age


def test_key_cards_show_stamps_and_app_has_pull() -> None:
    assert "<Fresh at={at} error={error} />" in (C / "Today.tsx").read_text(encoding="utf-8")
    assert "<Fresh at={health.updatedAt} error={health.error} />" in (C / "Health.tsx").read_text(encoding="utf-8")
    assert "<Fresh at={updatedAt} error={error} />" in (C / "FreshStart.tsx").read_text(encoding="utf-8")
    assert "<Fresh at={tasks.updatedAt} error={tasks.error} />" in (C / "Tasks.tsx").read_text(encoding="utf-8")
    assert "<Fresh at={errs.updatedAt} error={errs.error} />" in (C / "Systems.tsx").read_text(encoding="utf-8")
    for name in ("Streaks.tsx", "Upkeep.tsx"):
        assert "<Fresh at={updatedAt} error={error} />" in (C / name).read_text(encoding="utf-8"), name
    pull = (C / "PullToRefresh.tsx").read_text(encoding="utf-8")
    assert "window.dispatchEvent(new Event(REFRESH_EVENT))" in pull and "passive: true" in pull
    assert "<PullToRefresh onRefresh={basil.refresh} />" in (C.parent / "App.tsx").read_text(encoding="utf-8")
