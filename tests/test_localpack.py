"""Local place names: placeholders in the code, the real names only in a private file."""
from __future__ import annotations

from pathlib import Path

import pytest

from basil.cos import agendaradar
from basil.localpack import L, load


def test_without_a_file_the_placeholders_stay(tmp_path: Path) -> None:
    assert load(tmp_path / "none.yaml") == {}
    assert L("the FR clerk", {}) == "the FR clerk"


def test_whole_names_are_swapped_back_and_nothing_else(tmp_path: Path) -> None:
    file = tmp_path / "places.yaml"
    file.write_text("names:\n  FR: XX\n  Franklin: Example\n  acmeps: abc\n", encoding="utf-8")
    pack = load(file)
    assert L("FROM FR, Franklin (fr_check)", pack) == "FROM XX, Example (fr_check)"
    assert L(r"\bacmeps\b|acmepsx", pack) == r"\babc\b|acmepsx"


def test_a_broken_file_is_an_error(tmp_path: Path) -> None:
    file = tmp_path / "places.yaml"
    file.write_text("- not a mapping\n", encoding="utf-8")
    with pytest.raises(ValueError):
        load(file)


async def test_no_district_set_up_means_no_request() -> None:
    with pytest.raises(RuntimeError, match="no school district"):
        await agendaradar.http_get(agendaradar.BOARDBOOK)
