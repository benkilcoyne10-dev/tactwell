"""Capability map, the HUD side: GET /api/capabilities serves the map, and the command palette (Ctrl/Cmd+K)
lists every capability under its mission, searchable, with picking one asking Basil the phrase."""
from __future__ import annotations

import json
from pathlib import Path

from basil.cos.capmap import CapabilityMap

ROOT = Path(__file__).resolve().parent.parent
PALETTE = (ROOT / "hud" / "src" / "components" / "CommandPalette.tsx").read_text(encoding="utf-8")

LOG = """# Automatic changelog

### 2026-11-29 01:40 · BUILD · Signature tracker: by voice (1-signature-tracker) · shipped
Log each signature sheet for the school board nomination papers as it's filled.
- Files: x
- Try: "Basil, how many signatures do I have?"

### 2026-11-29 01:30 · BUILD · Lift log (5-lift-log) · failed
Rolled back.
- Try: "Basil, log my squat"
"""


def test_route_is_registered() -> None:
    src = (ROOT / "basil" / "server.py").read_text(encoding="utf-8")
    assert 'r.add_get("/api/capabilities", capabilities_get)' in src
    assert 'cmap.view(request.query.get("mission", ""))' in src
    assert 'getattr(basil, "capmap", None)' in src  # app.py keeps the map on the app as .capmap
    assert "self.capmap = CapabilityMap(" in (ROOT / "basil" / "app.py").read_text(encoding="utf-8")


def test_view_is_plain_json_with_groups_and_phrases(tmp_path: Path) -> None:
    path = tmp_path / "CHANGELOG_AUTO.md"
    path.write_text(LOG, encoding="utf-8")
    view = json.loads(json.dumps(CapabilityMap(path).view()))
    says = [i["say"] for g in view["groups"] for i in g["items"]]
    assert "Basil, how many signatures do I have?" in says
    assert "Basil, log my squat" not in says  # a failed item never reaches the map
    assert all({"id", "name", "say"} <= set(i) for g in view["groups"] for i in g["items"])  # what the palette reads
    assert all(g["name"] for g in view["groups"])
    assert view["total"] == len(says)


def test_mission_filter_narrows(tmp_path: Path) -> None:
    path = tmp_path / "CHANGELOG_AUTO.md"
    path.write_text(LOG, encoding="utf-8")
    narrowed = CapabilityMap(path).view("nothing-like-this")
    assert narrowed["groups"] == [] and narrowed["total"] == 0


def test_palette_lists_the_map_and_asks_on_pick() -> None:
    assert 'api<{ groups?: typeof caps }>("/api/capabilities")' in PALETTE
    assert "id: `can:${c.id}`, title: c.say, group: g.name" in PALETTE  # searchable by phrase and by mission
    assert "run: () => basil.send(c.say)" in PALETTE  # picking it asks, the same as saying it
    # the map comes after the commands, so an empty search still opens on Recent, Suggested and navigation
    assert "[...fromToday, ...commands, ...caps.flatMap(" in PALETTE


def test_palette_map_reads_only() -> None:
    """Listing what Basil can do never runs a house command: the only action is asking the phrase."""
    block = PALETTE[PALETTE.index("...caps.flatMap("):PALETTE.index("[fromToday, commands, caps, basil]")]
    assert "post(" not in block and "device(" not in block
