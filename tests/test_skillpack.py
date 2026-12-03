"""The starter skills: each passes the safety checks, runs in the real sandbox, gets its math right, and is
offered once as pending (never approved for the user)."""
from __future__ import annotations

import json

import pytest

from basil import skillpack
from basil.skills.manager import SkillManager
from basil.skills.registry import ToolRegistry
from basil.skills.safety import check_source
from basil.skills.sandbox import run_sandboxed

NAMES = {"date_math", "lift_trend", "macro_targets", "one_rep_max", "pace_calculator", "plate_math",
         "unit_convert", "va_combined_rating"}
LIFT_LOG = {"exercise": "bench press", "sessions": [  # newest first, as lift_history returns it
    {"day": "2026-11-25", "sets": ["195×5", "195×5"], "top": "195×5"},
    {"day": "2026-11-18", "sets": ["185×5", "185×6"], "top": "185×6"},
    {"day": "2026-11-11", "sets": ["185×5"], "top": "185×5"},
]}


def _source(name: str) -> str:
    return (skillpack.PACK / f"{name}.py").read_text(encoding="utf-8")


async def _run(name: str, args: dict | None = None, log: dict | None = None) -> dict:
    source = _source(name)
    meta = check_source(source).meta or {}

    async def call_tool(tool: str, tool_args: dict) -> tuple[bool, str]:
        assert tool == "lift_history"
        return True, json.dumps(log if log is not None else LIFT_LOG)

    out = await run_sandboxed(source, meta["test_args"] if args is None else args, call_tool,
                              meta.get("uses_tools", []), timeout_s=20)
    return out.result


def test_the_pack_is_all_there_and_passes_the_safety_checks() -> None:
    assert {p.stem for p in skillpack.pack_files()} == NAMES
    for path in skillpack.pack_files():
        report = check_source(path.read_text(encoding="utf-8"))
        assert report.ok, (path.name, report.errors)
        assert report.meta["name"] == path.stem
        assert report.meta["description"] and report.meta["input_schema"]["type"] == "object"
        assert set(report.meta["uses_tools"]) <= {"lift_history"}  # read-only, skill-callable tools only


@pytest.mark.parametrize("name", sorted(NAMES))
async def test_every_skill_runs_its_own_test_args_in_the_sandbox(name: str) -> None:
    result = await _run(name)
    assert isinstance(result, dict) and result.get("say")


async def test_plate_math() -> None:
    assert (await _run("plate_math", {"target": 225}))["per_side"] == [45, 45]
    assert (await _run("plate_math", {"target": 230}))["per_side"] == [45, 45, 2.5]
    assert (await _run("plate_math", {"target": 100, "unit": "kg"}))["per_side"] == [25, 15]
    short = await _run("plate_math", {"target": 227})
    assert short["loaded"] == 225 and "closest under 227" in short["say"]
    assert (await _run("plate_math", {"target": 30}))["ok"] is False


async def test_one_rep_max() -> None:
    out = await _run("one_rep_max", {"weight": 225, "reps": 5, "unit": "lb"})
    assert out["e1rm"] == 257.8
    assert out["say"] == "About 260 lb for one rep (from 225 x 5). 80% is 205, 85% is 220, 90% is 230."


async def test_macro_targets() -> None:
    out = await _run("macro_targets")
    assert (out["calories"], out["protein_g"], out["fat_g"], out["carbs_g"]) == (2340, 190, 70, 238)


async def test_va_combined_rating_follows_the_table() -> None:
    plain = await _run("va_combined_rating", {"ratings": [50, 30, 10]})
    assert (plain["combined_exact"], plain["combined"]) == (69, 70)  # 65 with 10 is 68.5, which the table makes 69
    both_knees = await _run("va_combined_rating", {"ratings": [30, 10, 10], "bilateral": [10, 10]})
    assert (both_knees["combined_exact"], both_knees["combined"]) == (45, 50)
    assert "bilateral" in both_knees["say"]
    one_knee = await _run("va_combined_rating", {"ratings": [20, 10], "bilateral": [10]})
    assert one_knee["combined_exact"] == 28  # a single limb gets no bilateral factor, and isn't dropped
    assert (await _run("va_combined_rating", {"ratings": [0]}))["combined"] == 0


async def test_date_math() -> None:
    until = await _run("date_math")
    assert (until["days"], until["weekdays"]) == (39, 27)
    assert until["say"] == "39 days (27 weekdays) until Tuesday, January 5, 2027."
    assert (await _run("date_math", {"today": "2026-11-27", "add_weekdays": 10}))["date"] == "2026-12-11"
    assert (await _run("date_math", {"start": "2026-12-01", "add_weeks": 2}))["date"] == "2026-12-15"


async def test_pace_calculator() -> None:
    out = await _run("pace_calculator")
    assert out["pace"] == "8:52"
    assert out["races"]["5K"] == "27:34" and out["races"]["half"] == "1:56:18"
    assert (await _run("pace_calculator", {"distance": 5, "unit": "km", "pace": "5:00"}))["time"] == "25:00"
    assert (await _run("pace_calculator", {"distance": 5}))["ok"] is False


async def test_unit_convert() -> None:
    assert (await _run("unit_convert"))["value"] == 220.46
    assert (await _run("unit_convert", {"value": 212, "from_unit": "F", "to_unit": "celsius"}))["value"] == 100
    assert (await _run("unit_convert", {"value": 1, "from_unit": "kg", "to_unit": "miles"}))["ok"] is False


async def test_lift_trend_reads_the_log_through_the_tool_door() -> None:
    out = await _run("lift_trend", {"exercise": "bench press"})
    assert [p["e1rm"] for p in out["points"]] == [212.0, 218.4, 223.4]
    assert out["say"].startswith("Bench press: estimated max up 11 lb (+5%) over 3 sessions")
    empty = await _run("lift_trend", {"exercise": "curl"}, log={"exercise": "curl", "sessions": []})
    assert "aren't enough" in empty["say"]


def test_offer_copies_each_skill_once_as_pending(tmp_path, db, bus) -> None:
    skills_dir = tmp_path / "skills"
    added = skillpack.offer(skills_dir, db)
    assert set(added) == NAMES
    text = (skills_dir / "plate_math.py").read_text(encoding="utf-8")
    assert text.startswith("# Basil starter skill 'plate_math'. It runs only after you approve it.")

    manager = SkillManager(skills_dir, ToolRegistry(), bus)
    manager.scan()
    assert {s.name: s.status for s in manager.skills.values()} == {n: "pending" for n in NAMES}
    assert not manager.approvals_path.exists()  # nothing approved on the user's behalf

    (skills_dir / "pace_calculator.py").unlink()  # The user deleted one: it stays deleted
    assert skillpack.offer(skills_dir, db) == []
    assert not (skills_dir / "pace_calculator.py").exists()


def test_offer_never_overwrites_a_skill_of_the_same_name(tmp_path, db) -> None:
    skills_dir = tmp_path / "skills"
    skills_dir.mkdir()
    mine = skills_dir / "unit_convert.py"
    mine.write_text("# The user's own\n", encoding="utf-8")
    assert "unit_convert" not in skillpack.offer(skills_dir, db)
    assert mine.read_text(encoding="utf-8") == "# The user's own\n"
