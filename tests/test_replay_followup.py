"""scripts/replay_followup.py: saved clips through the follow-up filter, on fakes only."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import replay_followup as rf  # noqa: E402


def _segments(folder: Path) -> None:
    (folder / "t.segments.json").write_text(json.dumps([
        {"clip": "a.wav", "parakeet": "I think we should have pasta tonight", "vosk": ""},
        {"clip": "b.wav", "parakeet": "", "vosk": "sure"},
        {"clip": "c.wav", "parakeet": "Hey Basil, what time is it?"},
        {"parakeet": "no clip name"},
    ]), encoding="utf-8")


def test_find_clips_reads_words_and_skips_vosk_flag(tmp_path: Path) -> None:
    _segments(tmp_path)
    clips = rf.find_clips(tmp_path)
    assert [c["clip"] for c in clips] == ["a.wav", "b.wav", "c.wav"]
    assert clips[1]["text"] == ""


@pytest.mark.asyncio
async def test_each_kind_of_clip_gets_its_reason() -> None:
    other = await rf.replay_clip("I think we should have pasta tonight", "other")
    assert other["outcome"] == "dropped" and "asked the model (everyday rules)" in other["why"]
    yes = await rf.replay_clip("I think we should have pasta tonight", "basil")
    assert yes["outcome"] == "accepted"
    empty = await rf.replay_clip("", "basil")
    assert empty["outcome"] == "dropped" and empty["why"] == "no words in the clip"
    named = await rf.replay_clip("Hey Basil, what time is it?", "other")
    assert named["outcome"] == "accepted" and "names Basil" in named["why"]
    offline = await rf.replay_clip("pasta tonight sounds good", None)
    assert offline["outcome"] == "dropped" and "can't be asked" in offline["why"]
    song = await rf.replay_clip("oh everything is an eye", "other", song=True)
    assert "song rules" in song["why"]


@pytest.mark.asyncio
async def test_expectations_flag_a_clip_that_disagrees(tmp_path: Path) -> None:
    _segments(tmp_path)
    rows = await rf.replay(rf.find_clips(tmp_path), "other", expect={"a.wav": "answer", "c.wav": "answer"})
    flagged = {r["clip"] for r in rows if r["mismatch"]}
    assert flagged == {"a.wav"}  # c.wav names him and is answered; a.wav was expected answered but dropped
    assert rf.line(rows[0]).startswith("MISMATCH a.wav: dropped")


def test_main_exit_code_and_summary(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _segments(tmp_path)
    labels = tmp_path / "labels.json"
    labels.write_text(json.dumps({"a.wav": "ignore"}), encoding="utf-8")
    assert rf.main(["--root", str(tmp_path), "--expect", str(labels)]) == 0
    assert "3 clips: 1 accepted, 2 dropped, 0 mismatched" in capsys.readouterr().out
    labels.write_text(json.dumps({"a.wav": "answer"}), encoding="utf-8")
    assert rf.main(["--root", str(tmp_path), "--expect", str(labels)]) == 1
    assert rf.main(["--root", str(tmp_path / "empty")]) == 1
