"""Asking Tailscale for its status never starts a program on the event loop."""
import subprocess
import threading

from basil import phone


async def test_tailscale_starts_off_the_loop_and_a_hang_is_an_answer(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    threads: list[threading.Thread] = []

    def fake(argv, **kw):  # type: ignore[no-untyped-def]
        threads.append(threading.current_thread())
        if "hang" in argv:
            raise subprocess.TimeoutExpired(argv, kw["timeout"])
        return subprocess.CompletedProcess(argv, 0, b"{}")

    monkeypatch.setattr(phone.shutil, "which", lambda name: "tailscale")
    monkeypatch.setattr(phone.subprocess, "run", fake)
    assert await phone._run("status", "--json") == (0, "{}")
    code, why = await phone._run("hang")
    assert code == 124 and "timed out" in why  # 124, as a shell timeout says: serve reads it as "turn on HTTPS"
    assert threading.main_thread() not in threads
