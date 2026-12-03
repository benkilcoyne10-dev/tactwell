"""The overnight run lock: one run at a time, and a lock left by a dead run doesn't block the night."""
from __future__ import annotations

import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "run_lock.py"


def _load():
    spec = importlib.util.spec_from_file_location("run_lock", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    return module


def test_one_run_at_a_time_and_stale_locks_are_taken_over(tmp_path, capsys):
    rl = _load()
    lock = tmp_path / "overnight.lock"
    assert rl.acquire("first", lock, now=1000.0) == 0 and lock.exists()
    assert rl.acquire("second", lock, now=1000.0 + 39 * 60) == 3  # 39 minutes in: still working
    assert "BUSY" in capsys.readouterr().out
    assert rl.acquire("third", lock, now=1000.0 + 101 * 60) == 0  # a run that died 101 minutes ago
    assert rl.release(lock) == 0 and not lock.exists() and rl.release(lock) == 0
    assert rl.main(["run_lock.py", "nonsense"]) == 2
