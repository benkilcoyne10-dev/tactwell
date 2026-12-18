"""The speaker log keeps the newest entries only: Basil runs for months."""
import asyncio

from basil.events import EventBus
from basil.hal.simulator import SimulatedSpeakers


def test_history_keeps_the_newest_200():
    speakers = SimulatedSpeakers(EventBus())

    async def run():
        for n in range(205):
            await speakers.speak(None, str(n))

    asyncio.run(run())
    assert len(speakers.history) == 200
    assert speakers.history[-1]["text"] == "204" and speakers.history[0]["text"] == "5"
