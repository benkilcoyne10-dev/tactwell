"""Name, open task count, the newest reminder and adding up a list are answered without the model."""
from basil.app import BasilApp
from tests.conftest import FakeAnthropic


async def test_said_to_basil(settings, clock) -> None:  # type: ignore[no-untyped-def]
    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()

    async def ask(text: str) -> str:
        reply = await basil.chat(text, session="zz-test-nl", source="voice")
        assert reply.get("protocol"), (text, reply)
        return reply["text"]

    try:
        for said in ("what's my name", "who am I", "do you know my name"):
            assert await ask(said) == f"You're {basil.instant.user_name}."
        await basil.board.add("Sweep the garage")
        for said in ("how many open tasks do I have", "how many tasks are left", "how many tasks do I have open"):
            assert await ask(said) == "1 task: Sweep the garage."
        await ask("remind me to call the bank in 3 hours")
        await ask("remind me to water the plants in 1 hour")
        latest = await ask("what's my latest reminder")
        assert latest.startswith("The last one you set: Water the plants, ")
        assert await ask("when is my last reminder") == latest
        assert "38" in await ask("add up 12, 19 and 7")
        assert "13" in await ask("what's the total of 4 and 9")
    finally:
        await basil.stop()
