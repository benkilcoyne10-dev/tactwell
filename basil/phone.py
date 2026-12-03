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
import shutil
from typing import Any
from urllib.parse import quote

from .presence import communicate


async def _run(*args: str, timeout: float = 6.0) -> tuple[int, str]:
    exe = shutil.which("tailscale") or (r"C:\Program Files\Tailscale\tailscale.exe"
                                        if shutil.which(r"C:\Program Files\Tailscale\tailscale.exe") else None)
    if exe is None:
        return 127, "tailscale is not installed"
    try:
        proc = await asyncio.create_subprocess_exec(exe, *args, stdout=asyncio.subprocess.PIPE,
                                                    stderr=asyncio.subprocess.STDOUT)
        out = await communicate(proc, timeout)
        return proc.returncode or 0, out.decode("utf-8", "replace")
    except (OSError, asyncio.TimeoutError) as exc:
        return 1, str(exc)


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
