""""When is mom's birthday?" and "whose birthday is next?" come from the saved people, no model."""
from basil.app import BasilApp
from tests.conftest import FakeAnthropic


async def test_said_to_basil(settings, clock) -> None:  # type: ignore[no-untyped-def]
    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()

    async def ask(q: str) -> dict:
        return await basil.chat(q, session="zz-test-bday", source="voice")

    try:
        assert not (await ask("when is mom's birthday")).get("protocol")  # none saved: the model
        for name, day in (("Pat", "01-05"), ("Nia", "12-01")):
            basil.db.execute("UPDATE people SET birthday=? WHERE name=?", (day, name))
        said = (await ask("when is mom's birthday"))["text"]  # the clock: Nov 26, 2026
        assert said == "Pat's birthday: Tuesday, January 5, in 40 days."
        assert (await ask("when's my sister's birthday"))["text"].startswith("Nia's birthday: Tuesday, December 1")
        assert (await ask("whose birthday is next"))["text"].startswith("Nia's birthday")
    finally:
        await basil.stop()
