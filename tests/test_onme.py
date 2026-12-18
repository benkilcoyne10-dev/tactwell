""""What's waiting on me?" reads only what the user can move; a shared speaker gets the count alone."""

from datetime import timedelta

from basil.app import BasilApp


async def test_on_me(settings, fake_client, clock) -> None:  # type: ignore[no-untyped-def]
    app = BasilApp(settings, client=fake_client, clock=clock, background=False)
    ask = app.instant.answer

    async def alone() -> bool:
        return True

    app.onme.private = alone
    assert await ask("what's waiting on me?", True) == "Nothing's waiting on you."
    today = clock.now().date()
    await app.loops.add("send Irma the deck", direction="i_owe", due=(today + timedelta(days=1)).isoformat())
    await app.loops.add("renew the license", direction="i_owe", due=(today + timedelta(days=30)).isoformat())
    await app.loops.add("send the signed form", direction="owed_to_me", due=today.isoformat())
    assert await ask("what do you need from me", True) == "1 thing waiting on you. Send Irma the deck, due tomorrow."
    assert await ask("what's waiting on me", False) is None
    assert await ask("what's waiting on me at the post office", True) is None

    async def shared() -> bool:
        return False

    app.onme.private = shared
    said = await ask("is anything waiting on me?", True)
    assert said is not None and said.startswith("1 thing waiting on you.") and "Irma" not in said
