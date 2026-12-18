"""A task moves back to the shopping list, and the newest task takes a new name, each with undo."""
from basil.cos.board import TaskBoard
from basil.cos.shopping import ShoppingList
from basil.undo import UndoJournal
from tests.test_instant import make


async def test_move_back_and_rename(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst = make(db, clock)[0]
    board, journal, shopping = TaskBoard(db), UndoJournal(db), ShoppingList(db)
    inst.board, inst.undo, journal.board = board, journal, board
    shopping.board, shopping.undo = board, journal
    inst.extras.append(shopping.instant)
    milk = await board.add("Milk")
    assert await inst.answer("move the milk to my shopping list", False) is None
    assert await inst.answer("move the meeting to my shopping list", True) is None
    assert await inst.answer("move the milk to my shopping list", True) == "Moved Milk to the shopping list."
    assert shopping.items() == ["milk"] and board.get(milk["id"])["state"] == "parked"
    assert (await journal.undo())["undone"]
    assert shopping.items() == [] and board.get(milk["id"])["state"] == "working"
    assert await inst.answer("rename my last task to call the bank", True) == "Renamed to Call the bank."
    assert board.get(milk["id"])["title"] == "Call the bank"
    assert (await journal.undo())["undone"]
    assert board.get(milk["id"])["title"] == "Milk"
