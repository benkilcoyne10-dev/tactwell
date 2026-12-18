""""move milk to my task list" moves it in code, and one undo puts both lists back."""
from basil.app import BasilApp
from tests.conftest import FakeAnthropic


async def test_move_to_tasks(settings, clock):
    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()

    async def say(text):
        r = await basil.chat(text, session="zz-test-move", source="voice")
        return (r.get("reply") or r.get("text")) if r.get("protocol") else None

    try:
        await say("add milk and eggs to my shopping list")
        assert await say("move the meeting to my task list") is None  # not on the shopping list
        assert await say("move milk to my task list") == "Moved milk to your tasks."
        assert basil.shopping.items() == ["eggs"]
        assert [t["title"] for t in basil.board.list()] == ["Milk"]
        assert "Done" in await say("undo that")
        assert basil.shopping.items() == ["milk", "eggs"]
        assert not [t for t in basil.board.list() if t["state"] != "parked"]
        assert await say("move eggs from my shopping list to my to do list") == "Moved eggs to your tasks."
    finally:
        await basil.stop()
