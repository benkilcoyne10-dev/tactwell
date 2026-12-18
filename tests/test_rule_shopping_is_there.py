""""Is there coffee on the shopping list" answers about coffee (0.2.0 said "No, there coffee is not on the list")."""
from __future__ import annotations

import pytest

from basil.cos.shopping import ShoppingList


@pytest.mark.parametrize("said,reply", [
    ("is there coffee on the shopping list", "Yes, coffee is on the list."),
    ("are there eggs on the grocery list", "Yes, eggs"),
    ("is there milk on my shopping list", "No, milk is not on the list."),
])
async def test_is_there_on_the_list(db, said, reply) -> None:  # type: ignore[no-untyped-def]
    shopping = ShoppingList(db)
    await shopping.instant("add eggs, bread and coffee to the shopping list", True)
    got = await shopping.instant(said, True)
    assert got is not None and got[0].startswith(reply) and got[1] == "shopping_read", got
    assert shopping.items() == ["eggs", "bread", "coffee"]
