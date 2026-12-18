"""Speech often writes "to do" as two words: the task quick answers take it."""
from tests.test_instant import make


async def test_to_do_as_two_words(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, _, board, _ = make(db, clock)
    await inst.answer("add call the bank to my to do list", True)
    assert board.added == ["Call the bank"] or board.added == ["call the bank"]
    await inst.answer("new to do: book the dentist", True)
    assert len(board.added) == 2
