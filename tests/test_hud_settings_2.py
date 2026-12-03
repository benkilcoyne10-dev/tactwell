"""HUD 2.0 leftovers, Basil -> Settings: the PC's settings and this screen's are each a design-system tile with an
icon header and a line on where they're saved; every row is still drawn from GET /api/settings."""
from __future__ import annotations

from pathlib import Path

SRC = (Path(__file__).resolve().parent.parent / "hud" / "src" / "components" / "SettingsPanel.tsx").read_text(
    encoding="utf-8")


def test_two_tiles_with_icon_headers() -> None:
    assert 'import { Card, TileHead } from "./Tile";' in SRC
    assert '<Group icon="spark" hue="violet" title={NAME}' in SRC
    assert '<Group icon="phone" hue="sky" title="System settings"' in SRC
    grp = SRC[SRC.index("function Group("):]
    grp = grp[:grp.index("\n}\n")]
    assert "<Card" in grp and "<TileHead icon={icon} hue={hue} title={title} />" in grp
    assert "deck-eyebrow" not in SRC


def test_rows_still_come_from_the_settings_api() -> None:
    assert 'useData<Page>("/api/settings", basil.version)' in SRC
    assert "data.server.map((r) => <ServerRow" in SRC and "data.device.map((r) => <DeviceRow" in SRC
    assert "Saved on the PC, the same on every screen." in SRC and "each screen decides for itself." in SRC
