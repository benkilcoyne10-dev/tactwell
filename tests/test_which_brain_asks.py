""""Which brain are you using?" says what is set to answer, no model."""
from basil.app import BasilApp
from tests.conftest import FakeAnthropic


async def test_said_to_basil(settings, clock) -> None:  # type: ignore[no-untyped-def]
    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()

    async def ask(question: str) -> str:
        reply = await basil.chat(question, session="zz-test-wb", source="voice")
        assert reply.get("protocol"), reply
        return reply["text"]

    try:
        assert (await ask("which brain are you using?")).startswith(
            "What you ask me goes to Claude and background jobs go to Claude.")
        basil.db.set_setting("brain.background", "local")
        assert "background jobs go to the model on this PC" in await ask("are you working offline")
        basil.db.set_setting("brain.mode", "local")
        assert "What you ask me goes to the model on this PC" in await ask("are you using Claude right now")
    finally:
        await basil.stop()
