"""HUD 2.0 leftovers, Connections -> This phone: notifications and "Basil on your phone" are design-system tiles
with icon headers (the switch, and how many setup steps are done, at the right) instead of the old panels."""
from __future__ import annotations

from pathlib import Path

DIR = Path(__file__).resolve().parent.parent / "hud" / "src" / "components"
PUSH = (DIR / "PushToggle.tsx").read_text(encoding="utf-8")
PHONE = (DIR / "PhoneSetup.tsx").read_text(encoding="utf-8")


def test_notifications_tile_keeps_its_switch_in_the_header() -> None:
    assert 'import { Card, TileHead } from "./Tile";' in PUSH
    head = PUSH[PUSH.index('<TileHead icon="bell" hue="sky" title="Notifications on this device">'):PUSH.index("</TileHead>")]
    assert 'className="switch"' in head and 'aria-label="Notifications"' in head
    assert '<Card className="p-5">{body}</Card>' in PUSH and '"panel"' not in PUSH


def test_phone_tile_counts_the_steps_done() -> None:
    assert 'import { Card, TileHead } from "./Tile";' in PHONE
    assert '<TileHead icon="phone" hue="sky" title={`${NAME} on your phone`}>' in PHONE
    assert '`${steps.filter((s) => s.done).length} of ${steps.length} steps`' in PHONE and '"Ready"' in PHONE
    assert 'className="panel"' not in PHONE
    # the link (with its token) still never shows off the PC running Basil
    assert "if (data.error) return null;" in PHONE
