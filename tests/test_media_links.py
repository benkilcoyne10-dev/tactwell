"""A media link works for its own file, for fifteen minutes, unaltered."""
from __future__ import annotations

from urllib.parse import parse_qs

from basil.medialinks import TTL_S, sign, valid


def test_expiry_and_tampering() -> None:
    q = {k: v[0] for k, v in parse_qs(sign("a.mp3", now=1000)).items()}
    assert valid("a.mp3", q["e"], q["s"], now=1000 + TTL_S - 1)
    assert not valid("a.mp3", q["e"], q["s"], now=1000 + TTL_S + 1)
    assert not valid("b.mp3", q["e"], q["s"], now=1000)
    assert not valid("a.mp3", str(int(q["e"]) + 60), q["s"], now=1000)
    assert not valid("a.mp3", "", "", now=1000) and not valid("a.mp3", "x", q["s"], now=1000)
