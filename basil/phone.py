"""Phone access over Tailscale: status, the private HTTPS address, and a scan-to-open QR code.

``tailscale serve`` puts Basil (still listening only on 127.0.0.1) behind a real HTTPS
certificate at https://<this-pc>.<tailnet>.ts.net, reachable only from devices signed in to
the same Tailscale account. The phone link carries the API token, so this module only ever
answers requests made from this PC itself (see server.is_local_request).
"""
from __future__ import annotations

import asyncio
import io
import json
import secrets
import shutil
import subprocess
from typing import Any
from urllib.parse import quote

from .claude_runner import clean_env
from . import vault

SAVED_SETTING = "auth.api_token"  # a token made by "Connect a phone", sealed (basil/vault.py); .env's own one wins
DOWNLOAD = "https://tailscale.com/download"
ADMIN_DNS = "https://login.tailscale.com/admin/dns"
HTTPS_STEP = "In the Tailscale admin page, under DNS, turn on MagicDNS and HTTPS Certificates, then press Connect again."


def find_tailscale() -> str | None:
    return shutil.which("tailscale") or shutil.which(r"C:\Program Files\Tailscale\tailscale.exe")


async def _run(*args: str, timeout: float = 6.0) -> tuple[int, str]:
    exe = find_tailscale()
    if exe is None:
        return 127, "tailscale is not installed"
    try:  # started on a worker thread: Windows can take a second to start a program, and the loop must not wait
        done = await asyncio.to_thread(subprocess.run, [exe, *args], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                       stderr=subprocess.STDOUT, timeout=timeout,
                                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), env=clean_env())
        return done.returncode, done.stdout.decode("utf-8", "replace")
    except subprocess.TimeoutExpired:
        return 124, "timed out"
    except OSError as exc:
        return 1, str(exc)


def saved_token(db: Any) -> str:
    """The API token "Connect a phone" made, or "" (none yet, or sealed on another PC / Windows user)."""
    try:
        return vault.unseal(db.get_setting(SAVED_SETTING, "") or "")
    except vault.VaultError:
        return ""


def ensure_token(basil: Any) -> bool:
    """Make sure an API token is set; True when one was made just now. Basil never writes .env, so it's kept sealed
    in the settings table and laid over the empty .env value at startup (app.py). This PC's own browser needs no
    token (server.is_local_request), so it keeps working; every other device now needs it."""
    if basil.settings.api_token:
        return False
    token = secrets.token_urlsafe(32)
    basil.db.set_setting(SAVED_SETTING, vault.seal(token))
    basil.settings.api_token = token
    basil.tickets = None  # tickets are signed with the token: start a new book with it
    return True


async def connect(port: int) -> dict[str, Any]:
    """One press of "Connect a phone": how far Tailscale gets on its own. A state the screen shows:
    install, signin, https, error, or serving (with the https address); minting the phone's key is the caller's."""
    if find_tailscale() is None:
        return {"state": "install", "link": DOWNLOAD}
    code, out = await _run("status", "--json", timeout=10)
    try:
        data = json.loads(out) if code == 0 else {}
    except ValueError:
        data = {}
    data = data if isinstance(data, dict) else {}
    if data.get("BackendState") != "Running":  # NeedsLogin, Stopped, or the service isn't up
        return {"state": "signin", "detail": str(data.get("BackendState") or "not running")}
    dns = str((data.get("Self") or {}).get("DNSName") or "").rstrip(".")
    if not dns or not data.get("CertDomains"):  # serve would wait for HTTPS to be turned on: say how instead
        return {"state": "https", "step": HTTPS_STEP, "link": ADMIN_DNS}
    code, out = await _run("serve", "--bg", str(port), timeout=20)  # private to the tailnet: never funnel
    if code != 0:
        low = out.lower()
        if code == 124 or "https" in low or "not enabled" in low or "login.tailscale.com" in low:
            return {"state": "https", "step": HTTPS_STEP, "link": ADMIN_DNS}
        return {"state": "error", "detail": (out.strip().splitlines() or ["tailscale serve failed"])[0][:200]}
    return {"state": "serving", "https_url": f"https://{dns}"}


async def tailscale_status(port: int) -> dict[str, Any]:
    code, out = await _run("status", "--json")
    if code == 127:
        return {"installed": False, "running": False}
    try:
        data = json.loads(out)
    except ValueError:
        return {"installed": True, "running": False, "error": out.strip()[:300]}
    me = data.get("Self") or {}
    dns = str(me.get("DNSName") or "").rstrip(".")
    running = data.get("BackendState") == "Running"
    info: dict[str, Any] = {"installed": True, "running": running, "state": data.get("BackendState"),
                            "dns_name": dns, "https_url": f"https://{dns}" if dns else "",
                            "cert_domains": data.get("CertDomains") or []}
    if running:
        code, serve = await _run("serve", "status", "--json")
        try:
            cfg = json.loads(serve) if code == 0 and serve.strip() else {}
        except ValueError:
            cfg = {}
        text = json.dumps(cfg)
        info["serving"] = f"127.0.0.1:{port}" in text or f"localhost:{port}" in text
    return info


def phone_url(base: str, token: str) -> str:
    return f"{base}/?token={quote(token)}" if token else f"{base}/"


def qr_svg(text: str) -> bytes:
    import qrcode
    import qrcode.image.svg

    img = qrcode.make(text, image_factory=qrcode.image.svg.SvgPathFillImage, box_size=10, border=2)
    buf = io.BytesIO()
    img.save(buf)
    return buf.getvalue()
