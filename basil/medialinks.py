"""Signed, short-lived links for /media (threat model T7).

A Cast speaker fetches a spoken clip by web address and can't send a token, so the address itself carries the proof:
an expiry and an HMAC over the file's name and that expiry. The key is made when Basil starts and kept in memory, so a
restart voids every old link; clips are short-lived anyway.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
import time

TTL_S = 15 * 60
_KEY = secrets.token_bytes(32)


def _mac(name: str, expires: int) -> str:
    return hmac.new(_KEY, f"{name}\n{expires}".encode(), hashlib.sha256).hexdigest()[:32]


def sign(name: str, now: float | None = None) -> str:
    """The query string that opens ``/media/<name>``."""
    expires = int((time.time() if now is None else now) + TTL_S)
    return f"e={expires}&s={_mac(name, expires)}"


def valid(name: str, expires: str, signature: str, now: float | None = None) -> bool:
    try:
        until = int(expires)
        return until > (time.time() if now is None else now) and hmac.compare_digest(signature, _mac(name, until))
    except (TypeError, ValueError):
        return False
