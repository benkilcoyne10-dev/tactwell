"""A dead connection never holds a conversation for the SDK's ten minutes. Fake client only."""
from __future__ import annotations

from basil.brain import engine

from conftest import FakeAnthropic, text_message


async def test_every_streamed_turn_has_its_own_time_limit(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from basil.app import BasilApp

    client = FakeAnthropic([text_message("Hi.")])
    app = BasilApp(settings, client, clock=clock, background=False)
    await app.start()
    try:
        await app.chat("hello there, how does a rainbow form?", session="zz-test-timeout")
    finally:
        await app.stop()
    assert client.stream_calls and all("timeout" in c for c in client.stream_calls)
    assert engine.STREAM_SILENCE_S <= 120
