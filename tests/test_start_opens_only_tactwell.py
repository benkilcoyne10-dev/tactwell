"""The start scripts open the browser only when Tactwell itself answers on its port, not any program there."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
OURS = {"ok": True, "hardware": "simulator", "brain": True}  # /api/ping's shape since 0.1.6 (0.2.0 adds "busy")


def _serve(body: dict):  # type: ignore[no-untyped-def]
    class H(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            data = json.dumps(body).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *_a: object) -> None:
            pass
    srv = HTTPServer(("127.0.0.1", 0), H)  # a free port: never the live 8765
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


@pytest.mark.parametrize("body,ours", [(OURS, True), ({"ok": True}, False), ({"status": "up"}, False)])
@pytest.mark.real_powershell
@pytest.mark.skipif(shutil.which("powershell") is None, reason="needs Windows PowerShell")
def test_windows_start_knows_its_own_ping(tmp_path: Path, body: dict, ours: bool) -> None:
    fn = re.search(r"function Test-AppRunning \{.*?\n\}\n", (ROOT / "installer/common.ps1").read_text(encoding="utf-8")
                   .replace("\r\n", "\n"), re.S).group(0)
    srv = _serve(body)
    try:
        (tmp_path / "t.ps1").write_text(f"$AppUrl = 'http://127.0.0.1:{srv.server_port}'\n{fn}\nWrite-Host (Test-AppRunning)\n",
                                        encoding="utf-8")
        done = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(tmp_path / "t.ps1")],
                              capture_output=True, text=True, timeout=60)
    finally:
        srv.shutdown()
    assert done.stdout.strip() == str(ours)


@pytest.mark.parametrize("body,ours", [(OURS, True), ({"ok": True}, False), ({"status": "up"}, False)])
@pytest.mark.skipif(shutil.which("bash") is None or shutil.which("curl") is None, reason="needs bash and curl")
def test_mac_start_knows_its_own_ping(body: dict, ours: bool) -> None:
    script = (ROOT / "installer/mac/Start Tactwell.command").read_text(encoding="utf-8")
    fn = next(line for line in script.splitlines() if line.startswith("is_tactwell()"))
    srv = _serve(body)
    try:
        done = subprocess.run(["bash", "-c", f'URL="http://127.0.0.1:{srv.server_port}"\n{fn}\nis_tactwell'],
                              capture_output=True, text=True, timeout=30)
    finally:
        srv.shutdown()
    assert (done.returncode == 0) is ours


def test_mac_start_never_opens_another_programs_page() -> None:
    script = (ROOT / "installer/mac/Start Tactwell.command").read_text(encoding="utf-8")
    first = script.index('-o /dev/null "$URL/"; then')
    assert script.index("if ! is_tactwell", first) < script.index('open "$URL"', first)
    assert 'if is_tactwell; then open "$URL"' in script  # the wait after starting, too
