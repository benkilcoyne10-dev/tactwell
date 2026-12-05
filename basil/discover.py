"""Look for Google Cast speakers on the local network: one mDNS question per network card, only when asked.

Names only, with the standard library. Nothing is connected to or played. Replies come from the network, so every
name is untrusted: cleaned, shortened and never handed to the assistant.

shortcut: no playback and no live list; add pychromecast to the download when speaking through a speaker ships.
"""
from __future__ import annotations

import socket
import struct
import time

MDNS = ("224.0.0.251", 5353)
SERVICE = "_googlecast._tcp.local"
MOST = 20  # names kept


def query() -> bytes:
    """A PTR question for the Cast service, asking for the answer to come back to us (the QU bit)."""
    name = b"".join(bytes([len(p)]) + p.encode() for p in SERVICE.split(".")) + b"\0"
    return struct.pack("!6H", 0, 0, 1, 0, 0, 0) + name + struct.pack("!2H", 12, 0x8001)


def _skip(data: bytes, at: int) -> int:
    """The offset just after the (possibly compressed) name at ``at``."""
    while True:
        size = data[at]
        if size >= 0xC0:
            return at + 2
        at += 1 + size
        if not size:
            return at


def friendly_names(data: bytes) -> list[str]:
    """The ``fn=`` names in one reply; [] for anything that isn't a well-formed answer."""
    found: list[str] = []
    try:
        _, flags, questions, *counts = struct.unpack_from("!6H", data)
        if not flags & 0x8000:
            return []
        at = 12
        for _ in range(questions):
            at = _skip(data, at) + 4
        for _ in range(min(sum(counts), 200)):
            at = _skip(data, at)
            kind, _, _, size = struct.unpack_from("!2HIH", data, at)
            at += 10
            end = at + size
            if kind == 16:  # TXT: length-prefixed strings
                while at < end:
                    text = data[at + 1:at + 1 + data[at]]
                    at += 1 + data[at]
                    if text.startswith(b"fn="):
                        name = "".join(c for c in text[3:].decode("utf-8", "replace") if c.isprintable()).strip()[:60]
                        if name:
                            found.append(name)
            at = end
    except (IndexError, struct.error):
        pass
    return found


def _addresses() -> list[str]:
    """This PC's own IPv4 addresses, so the question goes out on each network, not only the default one."""
    try:
        every = socket.gethostbyname_ex(socket.gethostname())[2]
    except OSError:
        every = []
    return [a for a in every if not a.startswith(("127.", "169.254."))] or ["0.0.0.0"]


def cast_speakers(wait_s: float = 3.0, to: tuple[str, int] = MDNS, addresses: list[str] | None = None) -> list[str]:
    """The names that answered within ``wait_s``. Blocking: call it in a thread."""
    sockets = []
    for address in addresses if addresses is not None else _addresses():
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.bind((address, 0))
            if address != "0.0.0.0":
                s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(address))
            s.sendto(query(), to)
            s.setblocking(False)
            sockets.append(s)
        except OSError:  # a card with no route for it
            s.close()
    names: set[str] = set()
    end = time.monotonic() + wait_s
    try:
        while sockets and time.monotonic() < end and len(names) < MOST:
            for s in sockets:
                try:
                    names.update(friendly_names(s.recv(9000)))
                except OSError:  # nothing yet, or this card refused
                    pass
            time.sleep(0.05)
    finally:
        for s in sockets:
            s.close()
    return sorted(names)[:MOST]
