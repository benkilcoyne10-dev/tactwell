"""Pending questions on Us: Basil's unconfirmed guesses, each a yes or no, nothing used until the user answers."""
from __future__ import annotations


async def test_questions_list_patterns_first_and_answers_take_them_off(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from aiohttp.test_utils import TestClient, TestServer

    from basil.app import BasilApp
    from basil.server import create_app
    from tests.conftest import FakeAnthropic

    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    client = TestClient(TestServer(create_app(basil)))
    await client.start_server()
    try:
        assert (await (await client.get("/api/us/questions")).json())["questions"] == []
        guess = basil.learning.infer("You like your coffee black", "said 'black coffee' twice")
        pattern = basil.learning.infer("You usually train between 6 and 7 AM", "9 of 11 workouts started then",
                                       tags=["insight"])
        body = await (await client.get("/api/us/questions")).json()
        assert [q["id"] for q in body["questions"]] == [pattern, guess]  # data-backed patterns first
        assert body["questions"][0] == {"id": pattern, "text": "You usually train between 6 and 7 AM",
                                        "evidence": "9 of 11 workouts started then", "kind": "pattern"}
        assert body["total"] == 2
        assert basil.learning.store.get(guess)["status"] == "proposed"  # nothing in use yet
        assert (await client.post(f"/api/memories/{guess}/answer", json={"answer": "yes"})).status == 200
        assert (await client.post(f"/api/memories/{pattern}/answer", json={"answer": "no"})).status == 200
        assert (await (await client.get("/api/us/questions")).json())["questions"] == []
        assert basil.learning.store.get(guess)["status"] == "active"
        assert basil.learning.store.get(pattern)["status"] == "rejected"  # kept, so it isn't guessed again
    finally:
        await client.close()
        await basil.stop()


def test_questions_cap_at_five(db) -> None:  # type: ignore[no-untyped-def]
    from basil.memory.learning import LearningMemory
    from basil.memory.store import MemoryStore

    learning = LearningMemory(MemoryStore(db))
    for i in range(7):
        learning.infer(f"Guess number {i} about the user's week", f"seen {i} times")
    out = learning.questions()
    assert len(out) == 5 and all(q["kind"] == "guess" for q in out)
    assert out[0]["text"] == "Guess number 0 about the user's week"  # oldest first at equal importance
