"""Program builder: the right split per day count, swaps that apply or are refused, never overwrites a file."""
from __future__ import annotations

import asyncio

import pytest

from basil.cos import programs
from basil.cos.programs import Programs
from basil.tools.files import Workspace


def test_splits_and_swaps() -> None:
    assert [d["day"] for d in Programs.build("Sam", 4)["plan"]] == ["Upper A", "Lower A", "Upper B", "Lower B"]
    assert len(Programs.build("Sam", 2)["plan"]) == 2
    swapped = Programs.build("Sam", 4, {"back squat": "Goblet squat"})
    assert swapped["plan"][1]["exercises"][0]["name"] == "Goblet squat"
    with pytest.raises(ValueError, match="not in the 4-day program"):
        Programs.build("Sam", 4, {"Snatch": "Clean"})
    with pytest.raises(ValueError):
        Programs.build("Sam", 6)
    assert "&lt;b&gt;" in Programs.page(Programs.build("<b>", 3))


def test_the_phrase_writes_a_new_file_each_time(tmp_path) -> None:  # type: ignore[no-untyped-def]
    p = Programs(Workspace(tmp_path))
    for expected in ["drafts/program-sam.html", "drafts/program-sam-2.html"]:
        said = asyncio.run(p.instant("Basil, build a 3 day program for sam", True))
        assert said and expected in said[0]
        assert programs.BRAND in p.workspace.path(expected).read_text(encoding="utf-8")
    assert asyncio.run(p.instant("build a program for me", True)) is None
    assert asyncio.run(p.instant("build a program for Sam", False)) is None
