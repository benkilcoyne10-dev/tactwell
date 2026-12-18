"""The last thing on the shopping list, and free space asked about "the computer"."""
from basil.cos.instant import _REMIND_MOVE_LAST
from basil.cos.power import ASKED_DISK
from basil.cos.shopping import ShoppingList


async def test_last_item_read_and_removed(db) -> None:  # type: ignore[no-untyped-def]
    shop = ShoppingList(db)
    assert (await shop.instant("remove the last thing from my shopping list", True))[0] == "The shopping list is empty."
    await shop.instant("add eggs and milk to my shopping list", True)
    assert (await shop.instant("what was the last thing I added to my shopping list", False))[0] == "Last added: milk."
    assert await shop.instant("take the last thing off my grocery list", False) is None
    assert (await shop.instant("take the last thing off my grocery list", True))[0] == "Took off milk."
    assert shop.items() == ["eggs"]


def test_wording() -> None:
    assert ASKED_DISK.match("how much free space is on the computer")
    assert ASKED_DISK.match("how much free space do you have")
    assert not ASKED_DISK.match("how much space is left")
    assert _REMIND_MOVE_LAST.match("change my last reminder to 5 pm")
