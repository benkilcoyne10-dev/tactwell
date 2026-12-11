"""The installer's last step: pair a phone with a QR code in the install window.

``python -m basil phone-pair`` asks the app running on this PC for "Connect a phone" (the same route the Connections
screen uses: Tailscale serve, private to the user's own devices, never funnel, and a new key for this one phone), then
draws the phone's link as a QR code in the console. Scanning it opens the phone app already signed in with that key.

It only talks to the app on 127.0.0.1, which answers this route only for a request made on this PC. The link carries
the phone's key, so it is drawn once and never written to a file or a log.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any, Callable

READY, NEEDS_STEP, FAILED = 0, 2, 1

# what each state the route answers asks of the user, in the install window's words
STEPS = {
    "install": "Tailscale isn't installed on this PC. Install it (the installer's phone access step), then try again.",
    "signin": "Tailscale isn't signed in on this PC. Click the Tailscale icon by the clock, choose Log in, then try "
              "again.",
}


def console_qr(text: str) -> str:
    """``text`` as a QR code of half-block characters, light modules drawn as blocks so it scans on a dark console.
    Two QR rows per text line, with a quiet zone of four modules around it."""
    import qrcode

    qr = qrcode.QRCode(border=4, error_correction=qrcode.constants.ERROR_CORRECT_L)
    qr.add_data(text)
    qr.make(fit=True)
    rows = qr.get_matrix()  # True = dark module
    if len(rows) % 2:
        rows = rows + [[False] * len(rows[0])]
    lines = []
    for top, bottom in zip(rows[0::2], rows[1::2]):
        line = []
        for t, b in zip(top, bottom):
            light_t, light_b = not t, not b
            line.append("█" if light_t and light_b else "▀" if light_t else "▄" if light_b else " ")
        lines.append("".join(line))
    return "\n".join(lines)


def _post(url: str) -> dict[str, Any]:
    req = urllib.request.Request(url, data=b"{}", method="POST", headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:  # noqa: S310 - always http://127.0.0.1
        return json.loads(r.read().decode("utf-8"))


def pair(port: int, post: Callable[[str], dict[str, Any]] = _post) -> tuple[int, list[str], str]:
    """(code, lines to show, the phone link or ""). READY with the link; NEEDS_STEP when the user has one thing to do
    first (its link, if any, is the last line); FAILED otherwise."""
    try:
        out = post(f"http://127.0.0.1:{int(port)}/api/phone/connect")
    except urllib.error.HTTPError as exc:
        return FAILED, [f"The app refused (HTTP {exc.code}). Use Connections, This phone, Connect a phone instead."], ""
    except (OSError, ValueError) as exc:
        return FAILED, [f"The app didn't answer ({type(exc).__name__}). Is it running?"], ""
    state = str(out.get("state") or "")
    if state == "ready" and out.get("phone_url"):
        return READY, [f"Private address: {out.get('https_url', '')}"], str(out["phone_url"])
    if state in STEPS:
        return NEEDS_STEP, [STEPS[state]], ""
    if state == "https":
        return NEEDS_STEP, [str(out.get("step") or ""), str(out.get("link") or "")], ""
    return FAILED, [f"Connect a phone stopped: {str(out.get('detail') or state or 'no answer')[:200]}"], ""
