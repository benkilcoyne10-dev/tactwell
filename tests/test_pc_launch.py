"""A PC command starts off the event loop, and still reports its output, exit code and timeout."""

import asyncio
import subprocess
import threading

from basil import pc


class Proc:
    pid, returncode = 1, 0

    def __init__(self, slow=False):
        self.slow, self.killed = slow, False

    def communicate(self, timeout=None):
        if self.slow:
            raise subprocess.TimeoutExpired("powershell.exe", timeout)
        return b"hello\n", b""

    def kill(self):
        self.killed = True


def run(monkeypatch, proc):
    threads = []

    def popen(argv, **kw):
        threads.append(threading.current_thread())
        return proc

    monkeypatch.setattr(pc.subprocess, "Popen", popen)
    monkeypatch.setattr(pc, "kill_tree", lambda pid: None)
    host = pc.PC.__new__(pc.PC)
    host.running = 0
    result = asyncio.run(host.execute("Get-Date"))
    assert threads[0] is not threading.main_thread() and host.running == 0
    return result


def test_output_and_exit_code(monkeypatch):
    assert run(monkeypatch, Proc()) == {"exit": 0, "output": "hello"}


def test_a_command_that_runs_too_long_is_stopped(monkeypatch):
    proc = Proc(slow=True)
    assert run(monkeypatch, proc)["exit"] is None and proc.killed
