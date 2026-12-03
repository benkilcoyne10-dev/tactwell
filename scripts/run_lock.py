"""One overnight run at a time: runs fire every 40 minutes, and one item can take longer than that.

    .venv\\Scripts\\python.exe scripts\\run_lock.py acquire <label>   -> ACQUIRED (exit 0), or BUSY (exit 3)
    .venv\\Scripts\\python.exe scripts\\run_lock.py release           -> removes the lock (exit 0)

A lock older than 100 minutes was left by a run that died, so it's taken over.
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOCK = ROOT / "data" / "overnight.lock"
STALE_S = 100 * 60


def acquire(label: str = "run", lock: Path = LOCK, now: float | None = None) -> int:
    now = time.time() if now is None else now
    lock.parent.mkdir(parents=True, exist_ok=True)
    if lock.exists():
        try:
            held = json.loads(lock.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            held = {}
        age = now - float(held.get("since") or 0)
        if age < STALE_S:
            print(f"BUSY: a run started {int(age // 60)} min ago ({held.get('label', '?')}) is still working")
            return 3
    lock.write_text(json.dumps({"since": now, "label": label, "pid": os.getpid()}), encoding="utf-8")
    print("ACQUIRED")
    return 0


def release(lock: Path = LOCK) -> int:
    lock.unlink(missing_ok=True)
    print("RELEASED")
    return 0


def main(argv: list[str]) -> int:
    if len(argv) < 2 or argv[1] not in ("acquire", "release"):
        print(__doc__)
        return 2
    return acquire(" ".join(argv[2:]) or "run") if argv[1] == "acquire" else release()


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
