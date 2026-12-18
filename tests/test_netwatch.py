"""The internet line (the user: "If internet goes down again recheck every 7 min"): rechecked every 7 minutes while it's
down, a blip isn't an outage, and a notice when it's back, only after 7 minutes or more."""
from __future__ import annotations

from typing import Any

from basil.netwatch import DOWN_EVERY_S, UP_EVERY_S, NetWatch


class Line:
    """The connection, scripted: each check pops the next answer (the last one repeats)."""

    def __init__(self, *answers: bool) -> None:
        self.answers = list(answers)
        self.calls = 0

    async def __call__(self) -> bool:
        self.calls += 1
        return self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]


def make(db, line: Line, said: list[str]) -> tuple[NetWatch, list[float]]:  # type: ignore[no-untyped-def]
    now = [1_764_000_000.0]

    async def sleep(s: float) -> None:
        now[0] += s

    async def notify(text: str) -> None:
        said.append(text)

    return NetWatch(db, None, notify=notify, probe=line, time_fn=lambda: now[0], sleep_fn=sleep), now


async def test_down_is_rechecked_every_seven_minutes_and_back_is_announced(db) -> None:  # type: ignore[no-untyped-def]
    said: list[str] = []
    line = Line(True, False, False, False, True)
    nw, now = make(db, line, said)
    assert await nw.check() is True and nw.next_delay() == UP_EVERY_S
    assert await nw.check() is False  # failed, re-tried 30 seconds later, failed again: now it counts
    assert line.calls == 3 and nw.next_delay() == DOWN_EVERY_S == 7 * 60
    assert nw.systems_line() == {"key": "internet", "label": "Internet", "ok": False,
                                 "value": "down 1 min, rechecking every 7 min"}
    assert "recheck every 7 minutes" in nw.summary()
    now[0] += DOWN_EVERY_S
    assert await nw.check() is False and line.calls == 4  # while it's down: one check each time, no re-try
    now[0] += DOWN_EVERY_S
    assert await nw.check() is True
    assert len(said) == 1 and said[0].startswith("The internet was out for 14 minutes (from ")
    assert nw.outages()[-1]["minutes"] == 14 and nw.systems_line()["value"] == "online"
    assert nw.summary().startswith("The internet is up. The last outage was 14 minutes")


async def test_a_blip_isnt_an_outage_and_a_short_one_isnt_announced(db) -> None:  # type: ignore[no-untyped-def]
    said: list[str] = []
    nw, now = make(db, Line(True, False, True), said)
    await nw.check()
    assert await nw.check() is True and nw.outages() == []  # one miss, fine 30 seconds later: a blip
    short, now2 = make(db, Line(True, False, False, True), said)
    await short.check()
    await short.check()
    now2[0] += 5 * 60
    await short.check()
    assert said == [] and short.outages()[-1]["minutes"] == 5  # logged for Systems, not announced


async def test_is_the_internet_down_is_answered_in_code(db) -> None:  # type: ignore[no-untyped-def]
    said: list[str] = []
    nw, _ = make(db, Line(True), said)
    assert await nw.instant("what's playing?", True) is None
    reply = await nw.instant("Is the internet down?", True)
    assert reply == ("The internet is up.", "netwatch")  # checked on the spot: nothing was known yet
    assert (await nw.instant("how's the wifi", False))[1] == "netwatch"  # reading is open to anyone
    for ask in ("are you online?", "are you connected to the internet", "are we still connected"):
        assert (await nw.instant(ask, True))[1] == "netwatch", ask
    assert await nw.instant("are you connected to the speaker", True) is None


async def test_offline_mode_says_what_still_works_only_while_down(db) -> None:  # type: ignore[no-untyped-def]
    from basil.app import OFFLINE_HELP

    nw, _ = make(db, Line(True, False, False), [])
    nw.offline_help = OFFLINE_HELP
    await nw.check()
    assert "local mind" not in nw.summary()  # up: nothing about offline mode
    await nw.check()
    said = nw.summary()
    assert said.endswith(OFFLINE_HELP) and "timers, reminders, tasks and notes still work" in said
