"""Dec 11, "intelligent learning within him": one test per loop. Outcomes of unasked notices and the quiet hold-back
(A), the nightly user model in the brain's context, capped and kept through a failed model call (B), and predictions
promoted to reliable only at 80% over 7+ checks (C)."""
from __future__ import annotations

from datetime import timedelta
from typing import Any

from basil.cos.checkins import Notifier
from basil.memory.silent import MAX_CHARS, MAX_LINES, SilentLearning


def say(db: Any, ts: float, words: str) -> None:
    db.execute("INSERT INTO episodes(ts, session, role, content) VALUES(?,?,?,?)", (ts, "s", "user", words))


async def test_a_outcomes_are_inferred_and_ignored_topics_held_back(db, bus, clock) -> None:  # type: ignore[no-untyped-def]
    said: list[str] = []

    async def speak(text: str, room: Any = None) -> None:
        said.append(text)

    clock.freeze(clock.now().replace(hour=14))
    learner = SilentLearning(db, clock)
    n = Notifier(db, bus, clock, speak)
    n.learner = learner
    money = "Budget note: groceries are at 80% of the month's budget."
    rain = "Heads up: rain starts at 3 PM, so the drive to the gym gets wet."
    out = []
    for day in range(5):
        clock.freeze(clock.now() + timedelta(days=1))
        out.append(await n.notify("budget", money))  # never answered
        sent = await n.notify("heads_up", rain)
        assert not sent.get("dropped")
        say(db, clock.now().timestamp() + 600, "thanks, how long does the rain last on the drive?")  # he engages
    assert [bool(o.get("dropped")) for o in out] == [False, False, False, False, True]
    assert out[-1]["learned"] and said.count(money) == 4 and said.count(rain) == 5
    for _ in range(3):  # the user's own reminders and safety alerts are never held back
        assert not (await n.notify("reminder", "Reminder: budget call")).get("dropped")
        assert not (await n.notify("security", "Budget note: groceries garage door open")).get("dropped")
    scores = learner.scores()
    assert scores["budget"][2] > 3 and scores["budget"][0] == 0
    assert scores["heads_up:weather"][0] > 3 and scores["heads_up:weather"][2] == 0
    ts = clock.now().timestamp()
    say(db, ts + 60, "not now")  # a bare "not now" right after a notice is about that notice
    assert learner.outcome(ts, "Your package from Amazon arrives today.") == "dismissed"
    say(db, ts + 7200 + 60, "where is that package from Amazon?")  # outside the two hours: says nothing
    assert learner.outcome(ts + 3 * 3600, "Your package from Amazon arrives today.") == "ignored"
    # as the record fades the topic gets another try
    clock.freeze(clock.now() + timedelta(days=10))
    assert not (await n.notify("budget", money)).get("dropped")


class Local:
    def __init__(self) -> None:
        self.fail = False

    async def ready(self) -> bool:
        return True

    async def complete(self, system: str, user: str, max_tokens: int) -> str:
        if self.fail:
            raise RuntimeError("model down")
        assert "<facts>" in user and "coaching clinic" not in user  # counts and times, never his messages
        lines = [f"- Line {i}: trains weekdays around noon and answers calendar clashes quickly." for i in range(25)]
        return "\n".join(lines[:3] + ["- Fresh start plan is behind."] + lines[3:])


class Brain:
    available = False

    def __init__(self) -> None:
        self.local = Local()

    def background_mode(self) -> str:
        return "local"


async def test_b_user_model_is_capped_injected_and_survives_a_model_failure(db, clock) -> None:  # type: ignore[no-untyped-def]
    brain = Brain()
    learner = SilentLearning(db, clock, brain)
    clock.freeze(clock.now().replace(hour=12))
    for d in range(10):
        say(db, (clock.now() - timedelta(days=d)).timestamp(), "Budget plan for the coaching clinic")
    assert not await learner.nightly()  # before quiet hours: nothing yet
    clock.freeze(clock.now().replace(hour=21, minute=30))
    assert await learner.nightly()
    block = learner.context_block()
    lines = block.splitlines()[1:]
    assert 0 < len(lines) <= MAX_LINES and len(block) <= MAX_CHARS
    assert not any("behind" in line for line in lines)  # neutral facts only
    assert not await learner.nightly()  # once a night
    brain.local.fail = True
    clock.freeze(clock.now() + timedelta(days=1))
    assert not await learner.nightly()
    assert learner.context_block() == block  # yesterday's model stays


async def test_c_predictions_are_promoted_only_when_reliable(db, clock) -> None:  # type: ignore[no-untyped-def]
    learner = SilentLearning(db, clock)
    start = clock.now().replace(hour=8, minute=0)
    for d in range(1, 15):
        say(db, (start - timedelta(days=d)).timestamp(), "morning, what's on today?")

    def day(n: int, first_at_hour: int) -> None:
        moment = start + timedelta(days=n)
        clock.freeze(moment.replace(hour=5))
        preds = learner.morning()
        assert any(p["kind"] == "first_message" for p in preds)
        say(db, moment.replace(hour=first_at_hour, minute=10).timestamp(), "morning")
        clock.freeze(moment.replace(hour=21, minute=30))

    for n in range(6):
        day(n, 8)
        assert learner.check() == 1
        assert learner.reliable() == []  # right, but fewer than 7 checks
    day(6, 8)
    learner.check()
    assert learner.reliable() and "First message to Basil around 8:00 AM" in learner.reliable()[0]
    assert "Reliable:" in learner.context_block()
    for n in (7, 8):  # two misses: 7 of 9 is under 80%
        day(n, 13)
        learner.check()
    assert learner.reliable() == []
