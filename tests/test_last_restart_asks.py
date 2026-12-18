""""When did you last restart?" is answered from how long he has been running."""
import time

import pytest

from basil.cos.instant import uptime_instant


@pytest.mark.parametrize("said", ["when did you last restart", "When did you start up?", "how long have you been up"])
async def test_answers(said: str) -> None:
    reply = await uptime_instant(lambda: time.time() - 7200)(said, True)
    assert reply and reply[0] == "I've been running for 2 hours.", reply


async def test_other_asks_pass() -> None:
    assert await uptime_instant(time.time)("when did you start the timer", True) is None
