"""How long a task has been on the list, and both lists in one reply."""
from basil.app import BasilApp


async def test_task_age_and_both_lists(settings, fake_client, clock):  # type: ignore[no-untyped-def]
    app = BasilApp(settings, client=fake_client, clock=clock, background=False, mcp_config={})

    async def ask(text: str) -> str:
        return (await app.chat(text, session="zz-test-age"))["text"]

    try:
        assert await ask("how old is my oldest task") == "No open tasks."
        await ask("add call the landlord to my task list")
        await ask("add milk to my shopping list")
        today = clock.now().timestamp()
        app.db.execute("UPDATE tasks SET created_at=?", (today - 3 * 86400,))
        assert (await ask("how old is my oldest task")).endswith("3 days ago.")
        assert (await ask("how long has call the landlord been on my list")).startswith("Call the landlord: added ")
        both = await ask("what's on my shopping list and my task list")
        assert both.startswith("On the list: milk. 1 task: Call the landlord")
        assert not fake_client.stream_calls  # all answered in code
    finally:
        app.db.close()
