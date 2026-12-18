"""Player notes are private: saved and read by the user only, never out loud and never with guests over."""
from __future__ import annotations

from basil.clock import Clock
from basil.cos.hold import REQUEST_SOURCE
from basil.cos.playernotes import PlayerNotes


async def test_notes_are_kept_per_player_and_read_back(db) -> None:  # type: ignore[no-untyped-def]
    n = PlayerNotes(db, Clock("America/Chicago"))
    assert "No player notes yet" in (await n.instant("who do I have player notes on?", True))[0]
    await n.instant("player note for Jake: work on his left hand", True)
    await n.instant("Basil, add a player goal for sam reed: win more ground balls", True)
    assert (await n.instant("list player notes", True))[0] == "Player notes on: Jake, Sam Reed."
    jake = (await n.instant("show me my player notes on jake", True))[0]
    assert "left hand" in jake and "ground balls" not in jake
    assert await n.instant("player notes for Jake", False) is None  # not the user: nothing
    assert await n.instant("how are the players doing?", True) is None


async def test_never_read_aloud_or_with_guests(db) -> None:  # type: ignore[no-untyped-def]
    guests = [False]
    n = PlayerNotes(db, Clock("America/Chicago"), lambda: guests[0])
    await n.instant("player note for Jake: work on his left hand", True)
    token = REQUEST_SOURCE.set("voice")
    try:
        assert "left hand" not in (await n.instant("player notes for Jake", True))[0]
    finally:
        REQUEST_SOURCE.reset(token)
    guests[0] = True
    for ask in ("player notes for Jake", "who do I have player notes on?"):
        said = (await n.instant(ask, True))[0]
        assert "guest mode" in said and "Jake" not in said
