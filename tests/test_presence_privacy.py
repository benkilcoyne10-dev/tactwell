"""Wakes when you walk up: the tablet's camera frames never leave the tablet and are never kept.

Pinned from the source: the presence code has no way to send (fetch, post, WebSocket, beacon) or keep (image
encoding, storage) a frame; it's 32x24 gray in memory, and it only runs in station mode behind its switch.
"""
from __future__ import annotations

import re
from pathlib import Path

from basil.flags import SWITCHES

SRC = Path(__file__).resolve().parents[1] / "hud" / "src"
FILES = (SRC / "presence.ts", SRC / "components" / "usePresence.ts")
FORBIDDEN = (r"\bfetch\(", r"\bpost\(", r"\bapi\(", r"WebSocket", r"sendBeacon", r"toDataURL", r"toBlob",
             r"localStorage", r"sessionStorage", r"indexedDB", r"MediaRecorder", r"\.send\(")


def test_frames_are_never_sent_or_kept() -> None:
    for f in FILES:
        src = f.read_text(encoding="utf-8")
        for pat in FORBIDDEN:
            assert not re.search(pat, src), f"{f.name} uses {pat}"
    hook = FILES[1].read_text(encoding="utf-8")
    assert "audio: false" in hook and "getTracks().forEach((t) => t.stop())" in hook  # camera released on unmount
    assert re.search(r"FRAME_W = 32;", FILES[0].read_text(encoding="utf-8"))


def test_only_on_a_station_behind_its_switch() -> None:
    amb = (SRC / "components" / "Ambient.tsx").read_text(encoding="utf-8")
    assert re.search(r'usePresence\(!!STATION && flags\.switches\.length > 0 && flags\.on\("23-wakes-when-you-walk-up"\)', amb)
    assert "23-wakes-when-you-walk-up" in SWITCHES and SWITCHES["23-wakes-when-you-walk-up"]["routes"] == []
