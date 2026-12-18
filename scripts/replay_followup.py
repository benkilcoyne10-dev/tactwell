"""Replay the saved voice tests through the follow-up filter: one line per clip, accepted or dropped, and why.

Run it before and after a change to the follow-up check (``VoicePipeline.addressed`` and what sits in front of it) so
a change is looked at on the user's real clips before it ships. It uses fakes only: the saved words stand in for the
speech-to-text, a scripted verdict stands in for the small model, no speaker or mic is touched and nothing is sent.

    .venv\\Scripts\\python.exe scripts\\replay_followup.py                    # every clip, the model says "other"
    .venv\\Scripts\\python.exe scripts\\replay_followup.py --verdict basil     # ... or says "basil" to everything
    .venv\\Scripts\\python.exe scripts\\replay_followup.py --verdict none      # the model can't be asked (offline)
    .venv\\Scripts\\python.exe scripts\\replay_followup.py --song              # with a song playing on the PC
    .venv\\Scripts\\python.exe scripts\\replay_followup.py --expect labels.json  # {"clip.wav": "answer"|"ignore"}:
                                                                              # a clip that disagrees is a MISMATCH, exit 1

The model's own judgment is not replayed (that needs a live call): what this checks is everything around it: clips
with no words, words that name him, the song and quiet-room rules it is given, and what happens when it can't be asked.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from basil.events import EventBus  # noqa: E402
from basil.voice.pipeline import (ADDRESSED_RULES, ADDRESSED_RULES_NOISY, ADDRESSED_RULES_SONG,  # noqa: E402
                                  VoicePipeline)

TESTS = ROOT / "data" / "voice_tests"
ROOM = "living_room"
RULE_NAMES = {ADDRESSED_RULES: "everyday rules", ADDRESSED_RULES_SONG: "song rules", ADDRESSED_RULES_NOISY: "noisy rules"}


class _Heard:
    def __init__(self, text: str) -> None:
        self.text = text

    async def transcribe(self, audio: bytes) -> str:
        return self.text


class _Judge:
    """The brain with the small model's verdict scripted; ``verdict`` None means it can't be asked."""

    def __init__(self, verdict: str | None) -> None:
        self.verdict, self.asked = verdict, []
        self.available = verdict is not None
        self.client = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    async def _create(self, **kw: Any) -> Any:
        self.asked.append(kw["system"])
        return SimpleNamespace(content=[SimpleNamespace(text=self.verdict)], usage=None)


class _Speakers:
    supports_queue = True
    conv_until = 0.0

    async def speak(self, *a: Any, **kw: Any) -> dict[str, Any]:  # never reached: an accepted clip stops at the brain
        return {"spoken": False}

    async def stop(self, room: Any = None) -> None:
        return None


class _Silent:
    name = "none"

    async def render(self, text: str) -> Any:
        raise RuntimeError("replay never speaks")


def find_clips(root: Path) -> list[dict[str, Any]]:
    """Every segment with a saved clip, from the ``*.segments.json`` files under ``root``: {clip, text, file}."""
    clips: list[dict[str, Any]] = []
    for path in sorted(root.rglob("*.segments.json")):
        try:
            segments = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(segments, list):
            continue
        for seg in segments:
            if not isinstance(seg, dict) or not seg.get("clip"):
                continue
            text = str(seg.get("parakeet") or seg.get("vosk") or "").strip()
            if text == "sure":  # Vosk's flag for "finished at the user's voice", not words
                text = str(seg.get("parakeet") or "").strip()
            clips.append({"clip": str(seg["clip"]), "text": text, "file": path.name})
    return clips


async def replay_clip(text: str, verdict: str | None, song: bool = False, last_reply: str = "") -> dict[str, Any]:
    """One clip through the follow-up window as the mic delivers it (``implicit``): {outcome, why}."""
    judge = _Judge(verdict)
    pipe = VoicePipeline(EventBus(), judge, _Heard(text), _Silent(), _Speakers())
    pipe.duck = SimpleNamespace(playing_on_pc=lambda: song)
    pipe._awake_until[ROOM] = pipe._time() + 8  # inside the window after Basil's answer
    if last_reply:
        pipe._last_reply[ROOM] = last_reply

    async def _took(*a: Any, **kw: Any) -> Any:
        return SimpleNamespace(handled_by="brain")

    pipe.handle_text = _took  # type: ignore[method-assign]
    result = await pipe.handle_audio(b"RIFF clip", room=ROOM, require_wake=True, implicit=True)
    accepted = result.handled_by != "ignored"
    if not text.strip("  .…"):
        why = "no words in the clip"
    elif judge.asked:
        why = f"asked the model ({RULE_NAMES.get(judge.asked[-1], 'wake check')}): {verdict}"
    elif pipe.wake.match(text)[0]:
        why = "names Basil: no check needed"
    elif verdict is None:
        why = "model can't be asked: not answered without \"hey basil\""
    else:
        why = "stopped before the model"
    return {"outcome": "accepted" if accepted else "dropped", "why": why}


async def replay(clips: list[dict[str, Any]], verdict: str | None, song: bool = False, last_reply: str = "",
                 expect: dict[str, str] | None = None) -> list[dict[str, Any]]:
    rows = []
    for c in clips:
        row = {**c, **await replay_clip(c["text"], verdict, song, last_reply)}
        want = (expect or {}).get(c["clip"])
        row["mismatch"] = bool(want) and (want == "answer") != (row["outcome"] == "accepted")
        rows.append(row)
    return rows


def line(row: dict[str, Any]) -> str:
    flag = "MISMATCH " if row["mismatch"] else ""
    return f"{flag}{row['clip']}: {row['outcome']} · {row['why']} · {row['text'][:60]!r}"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--verdict", choices=["basil", "other", "none"], default="other",
                    help="what the small model says (none: it can't be asked)")
    ap.add_argument("--song", action="store_true", help="a song is playing on the PC")
    ap.add_argument("--last-reply", default="", help="what Basil last said (a question lets an answer through)")
    ap.add_argument("--expect", help="JSON file: clip name -> \"answer\" or \"ignore\"")
    ap.add_argument("--root", default=str(TESTS), help="folder with the saved *.segments.json files")
    args = ap.parse_args(argv)
    clips = find_clips(Path(args.root))
    if not clips:
        print("no saved clips found")
        return 1
    expect = json.loads(Path(args.expect).read_text(encoding="utf-8")) if args.expect else None
    rows = asyncio.run(replay(clips, None if args.verdict == "none" else args.verdict, args.song, args.last_reply,
                              expect))
    for row in rows:
        print(line(row))
    took = sum(r["outcome"] == "accepted" for r in rows)
    bad = sum(r["mismatch"] for r in rows)
    print(f"{len(rows)} clips: {took} accepted, {len(rows) - took} dropped" + (f", {bad} mismatched" if expect else ""))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
