""""Who has my drill" and "what's the filter size" answer from what the user told Basil, or go to the model."""
from basil.cos.braindump import BrainDump
from basil.db import Database
from tests.conftest import Clock


async def test_lent_and_noted_facts(tmp_path):
    db = Database(tmp_path / "b.db")
    brain = BrainDump(db, Clock("America/Chicago"))

    async def alone() -> bool:
        return True

    brain.private = alone

    async def say(text):
        out = await brain.instant(text, True)
        return out[0] if out else None

    assert await say("who has my drill") is None
    assert await say("I lent Sam my drill") == "Noted: Sam has your drill."
    assert await say("my brother borrowed my ladder yesterday") == "Noted: your brother has your ladder."
    assert (await say("who has my drill?")).startswith("Sam has your drill, since ")
    assert "Your brother has your ladder" in await say("what have I lent out")
    assert await say("I got my drill back") == "Good, your drill is back."
    assert await say("who has my drill") is None
    for talk in ("I got my money back", "he borrowed my truck", "I lent a hand", "what's the filter size"):
        assert await say(talk) is None, talk

    assert await say("note that the filter size is 16 by 20") == "Noted."
    assert (await say("what's the filter size")).endswith("The filter size is 16 by 20.")
    assert await say("what's the filter") is None
    assert "filter size" in await say("what notes did I save today")

    brain.private = None
    assert "just you" in await say("what's the filter size")
    assert "just you" in await say("who has my ladder")
    db.close()
