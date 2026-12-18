""""I parked on level 3" is kept, and "where did I park" says it back; with nothing saved the model answers."""

from basil.app import BasilApp


async def test_parked(settings, fake_client) -> None:  # type: ignore[no-untyped-def]
    app = BasilApp(settings, client=fake_client, background=False)
    ask = app.instant.answer
    assert await ask("where did I park?", True) is None
    assert await ask("I parked on level 3", True) == "Got it: you parked on level 3."
    reply = await ask("where's my car", True)
    assert reply is not None and reply.startswith("You said you parked on level 3, today at "), reply
    assert await ask("I parked in the wrong spot, can I get a ticket?", True) is None
    assert await ask("where did I park", False) is None
    await ask("I parked on level 5", True)
    assert (await app.undo.undo())["undone"]
    assert "level 3" in str(await ask("where did I park", True))
