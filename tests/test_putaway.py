""""I put the passport in the drawer" comes back when asked; unknown things stay the model's."""

from basil.app import BasilApp


async def test_put_away(settings, fake_client, clock) -> None:  # type: ignore[no-untyped-def]
    app = BasilApp(settings, client=fake_client, clock=clock, background=False)
    ask = app.instant.answer

    async def alone() -> bool:
        return True

    app.putaway.private = alone
    assert await ask("where's my passport?", True) is None
    assert await ask("I put the passport in the desk drawer", True) == "Got it: the passport is in the desk drawer."
    assert await ask("where did I put my passport?", True) == "You told me today: the passport is in the desk drawer."
    assert await ask("I put my passport in my green bag", True) == "Got it: the passport is in your green bag."
    assert await ask("where is the passport", True) == "You told me today: the passport is in your green bag."
    assert await ask("where is the passport", False) is None
    assert await ask("I left my job in March", True) is None
    assert (await app.undo.undo())["undone"]
    assert "desk drawer" in str(await ask("where's my passport", True))

    async def shared() -> bool:
        return False

    app.putaway.private = shared
    assert "drawer" not in str(await ask("where's my passport", True))
