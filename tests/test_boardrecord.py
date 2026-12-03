"""Board record tracker: members' votes parsed from the minutes, attributed statements, each with its source."""
from __future__ import annotations

import json
from typing import Any

from basil.cos.boarddigest import clean_digest
from basil.cos.boardrecord import BoardRecord, names_in, parse_votes, register_board_record_tools

MINUTES = """the school district Board of Education, regular meeting minutes.
Motion by Pat Jones, second by Lee Park, to approve the 2026-27 preliminary budget. Roll call vote. Ayes: Jones,
Park, Smith, Chen. Nays: Olson. Absent: Kim. Motion carried 4-1.
Motion by Smith, seconded by Chen, to place an operating referendum on the April ballot. Motion carried 5-1 with
Olson voting no.
Motion by Olson, second by Park, to approve the consent agenda. Motion carried unanimously."""


class Digests:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self.rows = rows

    def list(self, limit: int = 20) -> list[dict[str, Any]]:
        return self.rows[:limit]


def record() -> BoardRecord:
    digest = {"headline": "", "items": [], "questions": [], "votes": parse_votes(MINUTES),
              "statements": [{"member": "Board Member Olson", "said": "the referendum asks too much of fixed-income "
                              "homeowners", "item": "operating referendum"}]}
    return BoardRecord(Digests([{"meeting": "2026-11-16", "kind": "minutes", "title": "", "digest": digest}]))


def test_names() -> None:
    assert names_in("Jones, Park, Smith and Dr. Chen") == ["Jones", "Park", "Smith", "Chen"]
    assert names_in("None") == []


def test_roll_calls_are_read_from_the_minutes() -> None:
    v = parse_votes(MINUTES)
    assert [x["motion"] for x in v] == ["approve the 2026-27 preliminary budget",
                                        "place an operating referendum on the April ballot",
                                        "approve the consent agenda"]
    assert v[0]["yes"] == ["Jones", "Park", "Smith", "Chen"] and v[0]["no"] == ["Olson"] and v[0]["absent"] == ["Kim"]
    assert v[0]["result"] == "carried" and v[0]["tally"] == "4-1" and v[0]["mover"] == "Pat Jones"
    assert v[1]["no"] == ["Olson"] and v[1]["yes"] == ["Smith", "Chen"] and v[1]["tally"] == "5-1"
    assert v[2]["result"] == "carried unanimously" and v[2]["yes"] == ["Olson", "Park"]
    assert parse_votes("The board discussed the budget. No action was taken.") == []


def test_a_members_record_with_sources() -> None:
    out = record().record("Olson")
    assert [(r["vote"], r["motion"][:14]) for r in out["votes"]] == [
        ("no", "approve the 20"), ("no", "place an opera"), ("yes", "approve the co")]
    assert all(r["source"] == "2026-11-16 minutes" for r in out["votes"] + out["statements"])
    assert out["statements"][0]["said"].startswith("the referendum asks")
    assert out["say"].startswith('Olson voted no on "approve the 2026-27 preliminary budget" (2026-11-16, 4-1)')


def test_an_issue_across_the_board() -> None:
    out = record().record(issue="referendum")
    assert {(r["member"], r["vote"]) for r in out["votes"]} == {("Smith", "yes"), ("Chen", "yes"), ("Olson", "no")}
    assert len(out["statements"]) == 1
    none = record().record("Kim", "referendum")
    assert none["votes"] == [] and none["say"].startswith("No recorded votes or statements for Kim on referendum")


async def test_instant_only_for_members_seen() -> None:
    r = record()
    said = await r.instant("How did Olson vote on the budget?", True)
    assert said and said[1] == "boardrecord" and said[0].startswith('Olson voted no on "approve the 2026-27')
    assert await r.instant("board record for Park", True) is not None
    assert await r.instant("how did the Lions vote", True) is None  # not a member seen in the minutes
    assert await r.instant("how did you vote", True) is None
    assert r.members()[0] in ("Olson", "Park")


async def test_tool() -> None:
    class Reg:
        tools: dict[str, Any] = {}

        def register(self, t: Any) -> None:
            self.tools[t.name] = t

    reg = Reg()
    register_board_record_tools(reg, record())
    tool = reg.tools["board_record"]
    assert "Olson" in (await tool.handler({}, None))["members"]
    out = await tool.handler({"member": "Chen", "issue": "budget"}, None)
    assert [v["vote"] for v in out["votes"]] == ["yes"] and "cite" in out["note"]


def test_statements_are_cleaned_and_only_attributed_ones_kept() -> None:
    d = clean_digest({"headline": "h", "items": [], "questions": [], "statements": [
        {"member": "Olson", "said": "  too   much ", "item": "referendum"}, {"member": "", "said": "anon"},
        "junk"]})
    assert d["statements"] == [{"member": "Olson", "said": "too much", "item": "referendum"}]
    assert clean_digest({"items": []})["statements"] == []
    json.dumps(d)


def test_the_app_and_digest_wire_it() -> None:
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent / "basil"
    assert 'digest["votes"] = parse_votes(text)' in (root / "cos" / "boarddigest.py").read_text(encoding="utf-8")
    assert 'self.flags.is_on("23-board-record-tracker")' in (root / "app.py").read_text(encoding="utf-8")


def test_every_name_in_a_roll_call_and_a_decimal_amount() -> None:
    from basil.cos.boardrecord import parse_votes

    [vote] = parse_votes("Motion by Smith, second by Lee, to approve a $1.5 million roof bond. "
                         "Ayes: Mr. Smith, Mrs. Lee, and Park. Motion carried.")
    assert vote["motion"].endswith("$1.5 million roof bond")
    assert all(name in str(vote) for name in ("Smith", "Lee", "Park")) and "'Mr'" not in str(vote)
