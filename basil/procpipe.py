"""A piped helper process whose creation doesn't hold the event loop.

asyncio.create_subprocess_exec runs CreateProcess on the loop, which has taken seconds on a busy PC. This
starts the program in a thread and offers the parts of asyncio's Process that Basil uses: stdin write/drain/close,
stdout and stderr readline/read, wait, kill, communicate and returncode.
"""
from __future__ import annotations

import asyncio
import contextlib
import subprocess
import threading
from typing import Any


class _Writer:
    def __init__(self, pipe: Any) -> None:
        self._pipe = pipe
        self._buffer = bytearray()
        self._lock = threading.Lock()  # one thread writes at a time, in order

    def write(self, data: bytes) -> None:
        self._buffer += data

    def _flush(self) -> None:
        with self._lock:
            data, self._buffer = memoryview(bytes(self._buffer)), bytearray()
            try:
                while data:  # unbuffered: a write may take only part
                    data = data[self._pipe.write(data):]
            except (OSError, ValueError) as exc:  # the program is gone, or the pipe is closed
                raise ConnectionResetError("the helper program closed its input") from exc

    async def drain(self) -> None:
        await asyncio.to_thread(self._flush)

    def close(self) -> None:
        def finish() -> None:
            with contextlib.suppress(OSError):
                self._flush()
            with self._lock, contextlib.suppress(OSError):
                self._pipe.close()

        threading.Thread(target=finish, daemon=True).start()  # a full pipe must not block the loop

    def is_closing(self) -> bool:
        return self._pipe.closed


class PipedProcess:
    def __init__(self, popen: subprocess.Popen[bytes], limit: int) -> None:
        loop = asyncio.get_running_loop()
        self._popen = popen
        self.pid = popen.pid
        self.stdin = _Writer(popen.stdin)
        self.stdout = self._reader(loop, popen.stdout, limit)
        self.stderr = self._reader(loop, popen.stderr, limit) if popen.stderr else None
        self._exited: asyncio.Future[int] = loop.create_future()
        threading.Thread(target=self._watch, args=(loop,), daemon=True).start()

    @staticmethod
    def _reader(loop: asyncio.AbstractEventLoop, pipe: Any, limit: int) -> asyncio.StreamReader:
        reader = asyncio.StreamReader(limit=limit, loop=loop)

        def pump() -> None:  # its own thread: a long-lived helper must not use up the loop's shared ones
            with contextlib.suppress(RuntimeError):  # the loop closed first
                try:
                    while chunk := pipe.read(65536):
                        loop.call_soon_threadsafe(reader.feed_data, chunk)
                except (OSError, ValueError):
                    pass
                finally:
                    with contextlib.suppress(OSError):
                        pipe.close()
                    loop.call_soon_threadsafe(reader.feed_eof)

        threading.Thread(target=pump, daemon=True).start()
        return reader

    def _watch(self, loop: asyncio.AbstractEventLoop) -> None:
        code = self._popen.wait()

        def done() -> None:
            if not self._exited.done():
                self._exited.set_result(code)

        with contextlib.suppress(RuntimeError):
            loop.call_soon_threadsafe(done)

    @property
    def returncode(self) -> int | None:
        return self._popen.poll()

    def kill(self) -> None:
        self._popen.kill()

    async def wait(self) -> int:
        return await asyncio.shield(self._exited)  # a caller's time limit must not cancel it for the others

    async def communicate(self) -> tuple[bytes, bytes]:
        self.stdin.close()

        async def rest(reader: asyncio.StreamReader | None) -> bytes:
            return await reader.read() if reader else b""

        out, err = await asyncio.gather(rest(self.stdout), rest(self.stderr))
        await self.wait()
        return out, err


async def spawn(argv: list[str], *, limit: int = 2 ** 16, **popen: Any) -> PipedProcess:
    """Start argv with piped stdin and stdout (stderr as given). `limit` is the longest line readline accepts."""
    starting = asyncio.ensure_future(asyncio.to_thread(
        subprocess.Popen, argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0, **popen))
    try:
        process = await asyncio.shield(starting)
    except asyncio.CancelledError:  # the program may still come up: don't leave it running
        def abandon(done: asyncio.Future[Any]) -> None:
            if done.exception() is None:
                done.result().kill()

        starting.add_done_callback(abandon)
        raise
    return PipedProcess(process, limit)
