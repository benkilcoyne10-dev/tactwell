"""A timed-out run takes its whole process tree with it."""
from __future__ import annotations

import subprocess

import pytest

from basil.claude_runner import run_tree


class Hung:
    pid = 4242

    def __init__(self, *args: object, **kwargs: object) -> None:
        self.calls = 0
        self.killed = False

    def communicate(self, input: object = None, timeout: float | None = None):  # type: ignore[no-untyped-def]
        self.calls += 1
        raise subprocess.TimeoutExpired("x", timeout or 0)

    def kill(self) -> None:
        self.killed = True


def test_a_timeout_stops_the_tree_and_never_hangs_on_the_pipe() -> None:
    made: list[Hung] = []
    stopped: list[int] = []

    def popen(*args: object, **kwargs: object) -> Hung:
        made.append(Hung())
        return made[-1]

    with pytest.raises(subprocess.TimeoutExpired):
        run_tree(["x"], input="hi", timeout=1, capture_output=True, popen=popen, kill=stopped.append)
    assert stopped == [4242] and made[0].killed and made[0].calls == 2
