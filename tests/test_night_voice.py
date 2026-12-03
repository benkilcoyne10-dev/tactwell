"""Night voice: after 10 PM replies play softer and the model keeps them short; urgent alerts stay at full volume."""
from __future__ import annotations

from datetime import datetime

from basil.voice.pipeline import NIGHT_VOLUME
from tests.conftest import CHICAGO, Recorder
from tests.test_voice import FakeBrain, make


async def test_replies_are_soft_at_night_and_full_by_day(bus) -> None:  # type: ignore[no-untyped-def]
    rec = Recorder(bus)
    pipe, _, _ = make(bus, FakeBrain("Lights are off."))
    night = [True]
    pipe.night_fn = lambda: night[0]
    await pipe.handle_text("lights off")
    assert rec.of("voice.say")[-1]["volume"] == NIGHT_VOLUME == 0.4
    assert rec.of("speaker.play")[-1]["volume"] == NIGHT_VOLUME  # the HUD plays the clip at that volume
    alert = await pipe.say("Smoke detected in the garage.", urgent=True)
    assert alert["volume"] == 1.0 and rec.of("speaker.play")[-1]["volume"] == 1.0
    night[0] = False
    await pipe.handle_text("lights on")
    assert rec.of("voice.say")[-1]["volume"] == 1.0


async def test_a_broken_night_check_never_mutes_basil(bus) -> None:  # type: ignore[no-untyped-def]
    pipe, _, _ = make(bus)

    def broken() -> bool:
        raise RuntimeError("clock gone")

    pipe.night_fn = broken
    assert pipe.soft() is False and (await pipe.say("Hello."))["volume"] == 1.0


async def test_app_wires_quiet_hours_and_keeps_alerts_loud(settings, fake_client) -> None:  # type: ignore[no-untyped-def]
    from basil.app import BasilApp

    app = BasilApp(settings, client=fake_client, background=False)
    try:
        app.clock.freeze(datetime(2026, 12, 5, 23, 15, tzinfo=CHICAGO))
        assert app.voice.soft()
        ctx = await app._context("what's tomorrow", "voice", "bedroom")
        assert "Night voice" in ctx and "one or two short sentences" in ctx
        assert "Night voice" not in await app._context("what's tomorrow", "chat", None)  # typed chat is unchanged
        rec = Recorder(app.bus)
        await app.notifier.notify("anomaly", "The back door is unlocked.", urgent=True)
        said = rec.of("voice.say")
        assert said and said[-1]["volume"] == 1.0  # an urgent alert breaking quiet hours keeps full volume
        app.clock.freeze(datetime(2026, 12, 5, 14, 0, tzinfo=CHICAGO))
        assert not app.voice.soft()
        assert "Night voice" not in await app._context("what's tomorrow", "voice", "bedroom")
    finally:
        app.db.close()
