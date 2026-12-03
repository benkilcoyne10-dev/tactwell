"""Phase progress rings on the Plan page: one ring per Fresh Start phase, wired to lib.phaseRings.

The ring maths is unit-tested in hud/tests/phase.test.ts (node); this pins the wiring and the rules
that matter to the user: rings follow the plan's own phase order, overdue shows red, and motion respects
reduced-motion."""
from __future__ import annotations

from pathlib import Path

HUD = Path(__file__).resolve().parent.parent / "hud"


def test_lib_exports_phase_rings():
    src = (HUD / "src" / "lib.ts").read_text(encoding="utf-8")
    assert "export function phaseRings(phases: string[], items: PhaseItem[]): PhaseRing[]" in src
    assert 'state === "late"' in src and "nextDays <= 7" in src


def test_plan_page_renders_rings_and_jump_targets():
    src = (HUD / "src" / "components" / "FreshStart.tsx").read_text(encoding="utf-8")
    assert "<PhaseRings rings={rings} />" in src
    assert "phaseRings(data?.phases ?? [], data?.items ?? [])" in src
    assert "id={phaseId(phase)}" in src  # tap a ring → its phase list
    assert "late: \"text-warn\"" in src and "soon: \"text-warn\"" in src
    assert "motion-safe:transition-all" in src


def test_node_suite_runs_phase_tests():
    pkg = (HUD / "package.json").read_text(encoding="utf-8")
    assert "tests/phase.test.ts" in pkg
    assert (HUD / "tests" / "phase.test.ts").exists()
