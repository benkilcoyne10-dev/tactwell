"""Piped helpers start off the event loop and behave like asyncio's Process."""
import asyncio
import subprocess
import sys
import threading
import time

import pytest

from basil import procpipe

ECHO = "import sys\nfor line in sys.stdin:\n    sys.stdout.write('got ' + line); sys.stdout.flush()\nsys.stderr.write('bye')"


async def test_talks_both_ways_and_ends():
    proc = await procpipe.spawn([sys.executable, "-I", "-c", ECHO], stderr=subprocess.PIPE)
    for word in ("one", "two"):
        proc.stdin.write(f"{word}\n".encode())
        await proc.stdin.drain()
        assert (await asyncio.wait_for(proc.stdout.readline(), 20)).split() == [b"got", word.encode()]
    assert proc.returncode is None
    out, err = await asyncio.wait_for(proc.communicate(), 20)
    assert (out, err, proc.returncode) == (b"", b"bye", 0)


async def test_a_slow_start_does_not_hold_the_loop(monkeypatch):
    real = subprocess.Popen
    threads = []

    def slow(*a, **k):
        threads.append(threading.current_thread())
        time.sleep(0.5)
        return real(*a, **k)

    monkeypatch.setattr(subprocess, "Popen", slow)
    starting = asyncio.create_task(procpipe.spawn([sys.executable, "-I", "-c", ECHO]))
    began = time.monotonic()
    await asyncio.sleep(0.05)
    assert time.monotonic() - began < 0.4
    proc = await starting
    assert threads[0] is not threading.current_thread()
    proc.kill()
    await asyncio.wait_for(proc.wait(), 20)


async def test_a_time_limit_on_wait_leaves_the_process_usable():
    proc = await procpipe.spawn([sys.executable, "-I", "-c", ECHO])
    with pytest.raises(asyncio.TimeoutError):
        await asyncio.wait_for(proc.wait(), 0.05)
    proc.kill()
    assert await asyncio.wait_for(proc.wait(), 20) != 0
    with pytest.raises(ConnectionResetError):
        for _ in range(50):
            proc.stdin.write(b"x" * 65536)
            await proc.stdin.drain()


async def test_cancelled_while_starting_leaves_nothing_running(monkeypatch):
    real = subprocess.Popen
    started = []

    def slow(*a, **k):
        time.sleep(0.2)
        started.append(real(*a, **k))
        return started[-1]

    monkeypatch.setattr(subprocess, "Popen", slow)
    task = asyncio.create_task(procpipe.spawn([sys.executable, "-I", "-c", ECHO]))
    await asyncio.sleep(0.05)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    for _ in range(200):
        if started and started[0].poll() is not None:
            break
        await asyncio.sleep(0.05)
    assert started[0].poll() is not None
    for pipe in (started[0].stdin, started[0].stdout):
        pipe.close()
