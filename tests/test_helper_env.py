"""Security review SR22: helper programs start without Basil's keys, tokens or PIN."""
import subprocess
from pathlib import Path

import pytest

from basil import pcadmin, phone, presence, procpipe, surround
from basil.brain import localbench
from basil.cos import securitywatch


@pytest.mark.parametrize("call", [
    lambda: securitywatch.run_command(["x"], 1),
    lambda: pcadmin.run_command(["x"], 1),
    lambda: localbench.authenticode([Path("a.dll")]),
], ids=["securitywatch", "pcadmin", "localbench"])
def test_helper_gets_no_secrets(monkeypatch, call):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    monkeypatch.setenv("BASIL_API_TOKEN", "x")
    seen = {}

    def fake(cmd, **kw):
        seen.update(kw)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(subprocess, "run", fake)
    call()
    env = {k.upper() for k in seen["env"]}
    assert "PATH" in env
    assert not env & {"ANTHROPIC_API_KEY", "BASIL_API_TOKEN"}


@pytest.mark.parametrize("call", [
    lambda: phone._run("status"),
    lambda: presence.output_of(["x"], 1),
    lambda: surround._spawn(["x"], ".", None),
], ids=["tailscale", "presence", "surround"])
async def test_async_helper_gets_no_secrets(monkeypatch, call):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    monkeypatch.setenv("BASIL_API_TOKEN", "x")
    seen = {}

    def fake(cmd, **kw):
        seen.update(kw)
        return subprocess.CompletedProcess(cmd, 0, b"", b"")

    async def fake_spawn(argv, **kw):
        seen.update(kw)

    monkeypatch.setattr(subprocess, "run", fake)
    monkeypatch.setattr(procpipe, "spawn", fake_spawn)
    monkeypatch.setattr(phone.shutil, "which", lambda name: "tailscale.exe")
    await call()
    env = {k.upper() for k in seen["env"]}
    assert "PATH" in env
    assert not env & {"ANTHROPIC_API_KEY", "BASIL_API_TOKEN"}
