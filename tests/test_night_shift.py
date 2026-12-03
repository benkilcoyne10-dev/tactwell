"""Night shift: jobs queued by the user run 1-5 AM on the local brain only (never a paid call), land in the workspace,
and show as one morning line; with no local brain they wait and say so. Fake local brain only."""
from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace
from typing import Any

from basil.clock import Clock
from basil.cos.nightshift import NightShift
from basil.tools.files import Workspace
from tests.conftest import CHICAGO


class _Local:
    def __init__(self, up: bool = True) -> None:
        self.up = up
        self.calls: list[str] = []

    async def ready(self) -> bool:
        return self.up

    async def complete(self, system: str, user: str, max_tokens: int) -> str:
        self.calls.append(user)
        return "# Note\n\n## Bottom line\nVBOC first. [check: hours]" if "<ask>" in user else "## Core message\nKids first."


def _shift(db, tmp_path, local: _Local):  # type: ignore[no-untyped-def]
    clock = Clock("America/Chicago")
    clock.freeze(datetime(2026, 12, 2, 14, tzinfo=CHICAGO))
    paid = SimpleNamespace(messages=SimpleNamespace(create=None))  # any paid call would crash the test
    brain = SimpleNamespace(local=local, client=paid)
    return NightShift(db, clock, brain, Workspace(tmp_path)), clock


async def test_queue_by_voice_runs_overnight_locally_and_waits_in_the_morning(db, tmp_path) -> None:  # type: ignore[no-untyped-def]
    local = _Local()
    shift, clock = _shift(db, tmp_path, local)
    said = shift.answer("Basil, night shift: talking points for the December board meeting", person=True)
    assert said.startswith('Queued for the night shift: talking points on "the December board meeting"')
    assert shift.answer("night shift: summarize what I know about VBOC and MSBC", person=False) is None
    shift.queue("summarize what I know about VBOC and MSBC")
    assert (await shift.run())["ran"] == 0 and local.calls == []  # 2 PM: off shift
    clock.freeze(datetime(2026, 12, 3, 2, tzinfo=CHICAGO))
    out = await shift.run()
    assert out == {"ran": 2, "left": 0}
    paths = [j["path"] for j in shift.jobs()]
    assert paths[0] == "drafts/2026-12-03-talking-points-the-december-board-meeting.md"
    assert paths[1] == "night-shift/2026-12-03-summarize-what-i-know-about-vboc.md"
    draft = (tmp_path / paths[0]).read_text(encoding="utf-8")
    assert "## Three points" in draft and "local brain" in draft  # missing sections labelled, not faked
    assert shift.heads_up() == []  # still on shift at 2 AM
    clock.freeze(datetime(2026, 12, 3, 7, tzinfo=CHICAGO))
    hu = shift.heads_up()
    assert hu[0]["text"].startswith('Night shift finished "talking points for the December board meeting" and 1 more')
    said = shift.answer("what did the night shift do?", person=True) or ""
    assert said.startswith('Finished: "talking points') and shift.heads_up() == []


async def test_no_local_brain_means_it_waits_never_a_paid_call(db, tmp_path) -> None:  # type: ignore[no-untyped-def]
    shift, clock = _shift(db, tmp_path, _Local(up=False))
    shift.queue("a coaching offer one-pager for new lacrosse clients")
    assert shift.jobs()[0]["kind"] == "offer"
    clock.freeze(datetime(2026, 12, 3, 3, tzinfo=CHICAGO))
    assert (await shift.run())["ran"] == 0
    assert "waits for the next night" in (shift.answer("what's on the night shift", person=True) or "")
    shift.brain.local = None
    assert (await shift.run())["left"] == 1


async def test_one_failing_job_never_blocks_the_ones_behind_it(db, tmp_path) -> None:  # type: ignore[no-untyped-def]
    class _Flaky(_Local):
        async def complete(self, system: str, user: str, max_tokens: int) -> str:
            if "zz-bad" in user:
                raise RuntimeError("local model hit its token limit")
            return await super().complete(system, user, max_tokens)

    shift, clock = _shift(db, tmp_path, _Flaky())
    shift.queue("zz-bad summary of everything")
    shift.queue("summarize what I know about VBOC")
    clock.freeze(datetime(2026, 12, 3, 2, tzinfo=CHICAGO))
    assert await shift.run() == {"ran": 1, "left": 1}
    assert "another try" in shift.jobs()[0]["note"] and shift.jobs()[1]["status"] == "done"
