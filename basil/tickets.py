"""Short-lived tickets for URLs, so the long-lived API token never sits in a URL.

A WebSocket can't carry a header from the browser, and an ``<img>``/``<audio>`` src can't either, so the HUD
used to put ``?token=`` on those URLs, where it lands in browser history, proxy logs and screenshots of the
address bar. Instead the HUD asks ``POST /api/ws-ticket`` (with the token in the header) for a ticket that:
* expires after ``TTL_S`` (10 minutes),
* is single-purpose: it only opens read-only GETs (media, camera frames, a listen-only WebSocket), never a
  POST, PATCH or DELETE,
* reveals nothing if it leaks, and is useless once expired.

A ticket is signed, not stored: its expiry, a random part, and an HMAC over both with a key made from the API
token. So a ticket survives a restart.

A screen that types to Basil over the WebSocket asks for a socket ticket instead: it lives ``SOCKET_TTL_S``, opens
/ws once and nothing else, and only that socket may send chat. A link's ticket can listen there but never speak
(security review, Nov 30, SR6). Used socket tickets are remembered until they expire. Nov 28: the overnight builder restarted Basil, every open HUD kept the
ticket it had for its links, each link came back 401 and counted as a wrong token, and the tablet station was
locked out for 15 minutes, its "Hey Basil" included. A new API token voids every ticket made with the old one.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import time
from typing import Callable

TTL_S = 600
MAX_LIVE = 500  # the most tickets the old in-memory book kept; signed tickets keep nothing
SOCKET_TTL_S = 60


class TicketBook:
    def __init__(self, now: Callable[[], float] = time.time, ttl_s: float = TTL_S,
                 secret: str | bytes = "") -> None:
        """``secret`` is the API token; the signing key is derived from it (the token itself never signs).
        Without one (Basil on this PC only), a random key: tickets then last until the next restart."""
        self._now = now  # wall-clock time: an expiry has to mean the same thing after a restart
        self.ttl_s = ttl_s
        raw = secret.encode() if isinstance(secret, str) else bytes(secret)
        self._key = hashlib.sha256(b"basil-ticket\x00" + raw).digest() if raw else secrets.token_bytes(32)
        self._spent: dict[str, int] = {}  # socket tickets already used, until they'd have expired anyway

    def issue(self, socket: bool = False, device: str = "") -> dict[str, object]:
        """``device``: the device key that asked, so revoking it voids the ticket too (SR7)."""
        ttl = SOCKET_TTL_S if socket else self.ttl_s
        expires = int(self._now() + ttl)
        owner = f"d{device}~" if device else ""
        body = f"{expires:x}.{'s~' if socket else ''}{owner}{secrets.token_urlsafe(12)}"
        return {"ticket": f"{body}.{self._sign(body)}", "expires_in": int(ttl)}

    @staticmethod
    def is_socket(ticket: str) -> bool:
        """Whether a ticket says it's a socket ticket (trust it only after ``check``)."""
        return str(ticket or "").partition(".")[2].startswith("s~")

    @staticmethod
    def device_of(ticket: str) -> str:
        """The device a ticket was made for, "" for the master token's or this PC's (trust it only after ``check``)."""
        parts = str(ticket or "").partition(".")[2].rpartition(".")[0].split("~")[:-1]
        return next((p[1:] for p in parts if p.startswith("d")), "")

    def spend(self, ticket: str, method: str) -> bool:
        """True the first time a live socket ticket is used."""
        if not self.is_socket(ticket) or self.check(ticket, method) != "ok":
            return False
        now = self._now()
        self._spent = {t: exp for t, exp in self._spent.items() if exp > now}
        if ticket in self._spent:
            return False
        self._spent[ticket] = int(ticket.partition(".")[0], 16)
        return True

    def check(self, ticket: str, method: str) -> str:
        """"ok", or why not: "bad" (not a ticket Basil signed), "expired", or "write" (a real ticket on a
        POST, PATCH or DELETE, which a ticket never opens)."""
        try:
            stamp, nonce, sig = str(ticket or "").split(".")
            expires = int(stamp, 16)
        except ValueError:
            return "bad"
        if not hmac.compare_digest(sig, self._sign(f"{stamp}.{nonce}")):
            return "bad"
        if expires <= self._now():
            return "expired"
        if str(method).upper() not in ("GET", "HEAD"):
            return "write"
        return "ok"

    def valid(self, ticket: str, method: str) -> bool:
        """True for a live ticket on a read-only request."""
        return self.check(ticket, method) == "ok"

    def _sign(self, body: str) -> str:
        mac = hmac.new(self._key, body.encode(), hashlib.sha256).digest()[:18]
        return base64.urlsafe_b64encode(mac).decode()
