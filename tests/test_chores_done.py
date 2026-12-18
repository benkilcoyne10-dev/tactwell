""""Did I water the plants today" answers from what the user said, or goes to the model."""
from datetime import datetime
from zoneinfo import ZoneInfo

from basil.cos.braindump import BrainDump
from basil.db import Database
from tests.conftest import Clock


async def test_chores_done(tmp_path):
    db = Database(tmp_path / "b.db")
    clock = Clock("America/Chicago")
    clock.freeze(datetime(2026, 12, 10, 9, 0, tzinfo=ZoneInfo("America/Chicago")))
    brain = BrainDump(db, clock)

    async def alone() -> bool:
        return True

    brain.private = alone

    async def say(text):
        out = await brain.instant(text, True)
        return out[0] if out else None

    assert await say("did I take my vitamins today") is None  # never mentioned: the model's
    assert await say("I took my vitamins") == "Noted."
    assert await say("did I take my vitamins today?") == "Yes, you took the vitamins today."
    assert await say("I just took the garbage out") == "Noted."
    assert await say("did I take out the trash") == "Yes, you took out the trash today."
    assert await say("I watered the plants yesterday") == "Noted."
    assert await say("when did I last water the plants") == "You watered the plants yesterday."
    clock.freeze(datetime(2026, 12, 14, 9, 0, tzinfo=ZoneInfo("America/Chicago")))
    assert await say("how long since I watered the plants") == "You watered the plants Wednesday, December 9, 5 days ago."
    assert (await say("did I water the plants today")).startswith("Not today that you've told me.")
    for talk in ("I did the math", "did I lock the door", "I took my time", "when did I mow the lawn"):
        assert await say(talk) is None, talk
    for heard, ask, said in (("I got a haircut", "when was my last haircut", "You got a haircut today."),
                             ("I paid my rent", "did I pay the rent", "Yes, you paid the rent today."),
                             ("I filled up on gas", "when did I last fill up the car", "You filled up the car today.")):
        assert await say(heard) == "Noted.", heard
        assert await say(ask) == said
    brain.private = None
    assert "just you" in await say("did I take my vitamins today")
    db.close()
