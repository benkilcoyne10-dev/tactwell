""""How much have I spent on you?" needs no model."""
import pytest

from basil.app import BasilApp
from tests.conftest import FakeAnthropic


@pytest.mark.parametrize("said,starts", [
    ("how much have I spent on you this month", "About "),
    ("how much did you cost today", "About $0.00 so far today"),
    ("what have you cost me so far today", "About $0.00 so far today"),
    ("how much money did you cost this week", "About $0.00 so far this week"),
])
async def test_said_to_basil(settings, clock, said, starts) -> None:  # type: ignore[no-untyped-def]
    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    try:
        reply = await basil.chat(said, session="zz-test-next", source="voice")
        assert reply.get("protocol") and reply["text"].startswith(starts), reply
    finally:
        await basil.stop()
