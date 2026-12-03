"""Plan burndown: the Fresh Start items carry when each step was resolved, and the Plan page draws the burndown.

The maths is unit-tested in hud/tests/burndown.test.ts; this pins the data it needs and the wiring."""
from __future__ import annotations

from pathlib import Path

HUD = Path(__file__).resolve().parent.parent / "hud"


async def test_marking_a_step_records_when(tmp_path) -> None:  # type: ignore[no-untyped-def]
    from datetime import date

    from basil.cos.fresh_start import FreshStart
    from basil.db import Database

    plan = tmp_path / "plan.yaml"
    plan.write_text("moved_in: 2026-12-01\nphases: [Move, Launch]\nitems:\n"
                    "  - {key: a, phase: Move, title: Utilities, first_action: Call, due: 2026-12-02}\n"
                    "  - {key: b, phase: Launch, title: LLC, first_action: File}\n", encoding="utf-8")
    fs = FreshStart(plan, Database(tmp_path / "fs.db"), today_fn=lambda: date(2026, 12, 3), time_fn=lambda: 1_764_770_000.0)
    item = await fs.mark("a", "done")
    assert item["status"] == "done" and item["updated_at"] == 1_764_770_000.0
    snap = fs.snapshot()
    assert snap["moved_in"] == "2026-12-01"
    assert [i["updated_at"] for i in snap["items"]] == [1_764_770_000.0, None]
    assert (await fs.mark("a", "todo"))["updated_at"] is None  # reopening un-burns it


def test_fresh_start_items_expose_updated_at() -> None:
    src = (Path(__file__).resolve().parent.parent / "basil" / "cos" / "fresh_start.py").read_text(encoding="utf-8")
    assert '"updated_at": st.get("at")' in src and '"moved_in": moved.isoformat()' in src


def test_plan_page_draws_the_burndown() -> None:
    fs = (HUD / "src" / "components" / "FreshStart.tsx").read_text(encoding="utf-8")
    assert "<Burndown items={data.items} movedIn={data.moved_in} />" in fs
    chart = (HUD / "src" / "components" / "Burndown.tsx").read_text(encoding="utf-8")
    assert "move-in" in chart and 'strokeWidth="2"' in chart and 'className="sr-only"' in chart
    assert "onMouseEnter" in chart  # hover layer
    assert "export function burndown(" in (HUD / "src" / "lib.ts").read_text(encoding="utf-8")
    assert "tests/burndown.test.ts" in (HUD / "package.json").read_text(encoding="utf-8")
