import asyncio
from datetime import datetime

import pytest

from basil.cos import dryrun
from basil.cos.instant import Instant


class Clock:
    def now(self):
        return datetime(2026, 12, 15, 12, 0)


def ask(text, person=True):
    return asyncio.run(dryrun.instant(text, person))


@pytest.mark.parametrize("said,expect", [
    ("what would you do if I said turn on the kitchen lights", "turn the kitchen lights on"),
    ("What would you do if I said \"dim the lights to 40%\"", "set the lights to 40 percent"),
    ("what would you do if I said set a timer for 10 minutes", "10 minutes timer"),
    ("what would you do if I said set the thermostat to 68", "set the thermostat to 68 degrees"),
    ("what would you do if I said remind me to call the vet tomorrow", "set a reminder to call the vet"),
])
def test_names_the_action_and_says_it_did_nothing(said, expect):
    reply, name = ask(said)
    assert expect in reply and reply.endswith("I haven't done it.") and name == "dry_run"


@pytest.mark.parametrize("said", [
    "unlock the front door", "open the garage", "send a text to Dolores", "email Irma the plan",
    "call Nia", "disarm the alarm", "pay the electric bill",
])
def test_refuses_to_practise_anything_that_unlocks_opens_sends_or_pays(said):
    reply, _ = ask(f"what would you do if I said {said}")
    assert reply.startswith("I won't practise that one")
    assert "I'd " not in reply


def test_unknown_sentence_says_it_cannot_tell_and_a_stranger_gets_nothing():
    reply, _ = ask("what would you do if I said how is the weather")
    assert "can't tell from the words alone" in reply
    assert ask("what would you do if I said turn on the lights", person=False) is None
    assert ask("turn on the lights") is None


def test_it_never_calls_a_handler():
    class Boom(Instant):
        async def _lights(self, *a, **k):
            raise AssertionError("ran a light")

        async def _plug(self, *a, **k):
            raise AssertionError("ran a plug")

        async def _set_timer(self, *a, **k):
            raise AssertionError("started a timer")

        async def _thermostat(self, *a, **k):
            raise AssertionError("set the thermostat")

    inst = Boom(Clock())
    dryrun.register(inst)
    said = asyncio.run(inst.answer("what would you do if I said turn off the porch lamp", True))
    assert said and said.startswith("I'd turn the porch lamp off")
