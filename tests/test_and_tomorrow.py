"""After an instant answer, "and tomorrow?" asks the same thing about that day, in code."""
from basil.cos.instant import Instant


class Clock:
    def __init__(self, clock):  # type: ignore[no-untyped-def]
        self.at = clock.now()

    def now(self):  # type: ignore[no-untyped-def]
        return self.at


async def test_and_tomorrow_asks_again_about_that_day(clock):
    inst = Instant(Clock(clock))
    today = await inst.answer("what's the date?", True)
    tomorrow = await inst.answer("And tomorrow?", True)
    assert tomorrow and tomorrow != today and tomorrow.startswith("Tomorrow is")


async def test_it_ends_after_two_minutes_or_any_other_turn(clock):
    from datetime import timedelta

    frozen = Clock(clock)
    inst = Instant(frozen)
    assert await inst.answer("what's the date?", True)
    frozen.at += timedelta(seconds=121)
    assert await inst.answer("and tomorrow?", True) is None
    assert await inst.answer("what's the date?", True)
    assert await inst.answer("tell me a story", True) is None
    assert await inst.answer("and tomorrow?", True) is None


async def test_an_action_is_never_repeated(clock):
    inst = Instant(Clock(clock))
    assert await inst.answer("flip a coin", True)
    assert await inst.answer("and tomorrow?", True) is None
    assert inst._asked is None


async def test_and_in_london_follows_a_time_somewhere_else(clock):
    inst = Instant(Clock(clock))
    assert (await inst.answer("what time is it in Tokyo?", True)).endswith("in Tokyo.")
    assert (await inst.answer("and in London?", True)).endswith("in London.")
    assert (await inst.answer("what about in Paris", True)).endswith("in Paris.")
    assert await inst.answer("what's the date?", True)
    assert await inst.answer("and in London?", True) is None


async def test_and_the_day_after_counts_on_from_the_day_asked(clock):
    from datetime import timedelta

    inst = Instant(Clock(clock))
    two_out = (clock.now() + timedelta(days=2)).strftime("%A")
    three_out = (clock.now() + timedelta(days=3)).strftime("%A")
    assert await inst.answer("what's the date?", True)
    assert (await inst.answer("and the day after?", True)).startswith("Tomorrow is")
    assert two_out in await inst.answer("and the day after?", True)
    assert three_out in await inst.answer("what about the day after", True)


async def test_the_day_after_and_yesterday_are_left_to_the_model_when_unanswerable(clock):
    from basil.cos.instant import _day_after

    today = clock.now()
    assert _day_after(f"date {today.strftime('%A')}", today) == "tomorrow"
    last = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"][(today.weekday() + 6) % 7]
    assert _day_after(f"date {last}", today) is None
    inst = Instant(Clock(clock))
    assert await inst.answer("what's the date?", True)
    assert await inst.answer("and yesterday?", True) is None
