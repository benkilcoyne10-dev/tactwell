"""Loop watchdog: where Basil's event loop is when it's held up.

The desk mic, the tablet's surround stream and every answer go through that one loop, so a
pause shows up as a late packet downstairs or a clipped start of a reply. Nothing said *what* held it up.

A small thread posts a heartbeat to the loop every 50 ms. When one is still waiting after ``threshold`` (80 ms), it
looks at the loop thread's stack right then, while the loop is still stuck, and keeps it: the newest 50 in memory
(``recent()``, for Systems), and in basil.log, at most once every 10 s unless the pause ran over 300 ms. Read-only:
it changes nothing, and costs one wake-up of the loop per 50 ms.
"""
from __future__ import annotations

import asyncio
import logging
import sys
import threading
import time
import traceback
from collections import deque
from typing import Any

log = logging.getLogger(__name__)

THRESHOLD_S = 0.08
INTERVAL_S = 0.05
LOG_EVERY_S = 10.0
ALWAYS_LOG_S = 0.3
KEEP = 50


def _frames(frame: Any, depth: int = 80) -> list[str]:  # an import chain alone runs 20+ frames deep
    """The innermost ``depth`` frames, one short line each (file:line in function), innermost last."""
    out = []
    for fs in traceback.extract_stack(frame)[-depth:]:
        name = fs.filename.replace("\\", "/")
        short = "/".join(name.split("/")[-2:])
        ours = "/basil/basil/" in name.lower() and "/site-packages/" not in name.lower()
        out.append(f"{'basil:' if ours else ''}{short}:{fs.lineno} {fs.name}")
    return out


def quiet_dropped_sockets(loop: Any, context: dict[str, Any]) -> None:
    """A phone or tablet dropping its connection isn't an error (Windows logs it as one); everything else is."""
    handle = context.get("handle")
    if (isinstance(context.get("exception"), (ConnectionResetError, ConnectionAbortedError))
            and "_call_connection_lost" in f"{context.get('message', '')} {handle!r}"):
        sock = getattr(getattr(getattr(handle, "_callback", None), "__self__", None), "_sock", None)
        if sock is not None:
            sock.close()  # asyncio left it open when its own shutdown failed
        logging.getLogger(__name__).debug("a client dropped its connection")
        return
    loop.default_exception_handler(context)


class LoopWatch:
    def __init__(self, loop: asyncio.AbstractEventLoop, threshold: float = THRESHOLD_S, interval: float = INTERVAL_S,
                 clock: Any = time.monotonic) -> None:
        self.loop = loop
        self.threshold = threshold
        self.interval = interval
        self._clock = clock
        self._ident = 0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._recent: deque[dict[str, Any]] = deque(maxlen=KEEP)
        self._logged_at = 0.0
        self.count = 0

    def start(self) -> None:
        """Call from the loop's own thread."""
        if self._thread is not None:
            return
        self._ident = threading.get_ident()
        self._thread = threading.Thread(target=self._run, name="loop-watch", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def recent(self) -> list[dict[str, Any]]:
        return list(self._recent)

    def summary(self) -> dict[str, Any]:
        """For Systems: pauses since start, the longest kept one, and where it was (Basil's own line when there is one)."""
        kept = self.recent()
        worst = max(kept, key=lambda h: h["ms"], default=None)
        where = ""
        if worst:
            stack = worst["stack"]
            where = next((f for f in reversed(stack) if f.startswith("basil:")), stack[-1] if stack else "")
        return {"count": self.count, "worst_ms": worst["ms"] if worst else 0, "where": where.removeprefix("basil:")}

    def _run(self) -> None:
        while not self._stop.is_set():
            beat = threading.Event()
            t0 = self._clock()
            try:
                self.loop.call_soon_threadsafe(beat.set)
            except RuntimeError:  # the loop is closed: Basil is stopping
                return
            if not beat.wait(self.threshold):
                frame = sys._current_frames().get(self._ident)
                stack = _frames(frame) if frame is not None else []
                beat.wait(10.0)
                self._held(self._clock() - t0, stack)
            self._stop.wait(self.interval)

    def _held(self, seconds: float, stack: list[str]) -> None:
        self.count += 1
        entry = {"at": time.time(), "ms": round(seconds * 1000), "stack": stack}
        self._recent.append(entry)
        now = self._clock()
        if seconds >= ALWAYS_LOG_S or now - self._logged_at >= LOG_EVERY_S:
            self._logged_at = now
            # the innermost frames, plus Basil's own innermost frame when it's further out (a 3.3 s import and a
            # subprocess start were logged with no Basil frame in sight, so their callers stayed unknown)
            shown = list(reversed(stack[-6:]))
            ours = next((f for f in reversed(stack[:-6]) if f.startswith("basil:")), "")
            log.info("loop held up %d ms (%d so far) at: %s%s", entry["ms"], self.count, " <- ".join(shown),
                     f" ... from {ours}" if ours else "")
