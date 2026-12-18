"""The shopping list is kept and read in code, with no model call."""
from basil.cos.shopping import ShoppingList, register_shopping_tools
from basil.skills.registry import ToolRegistry
from basil.undo import UndoJournal
from tests.test_instant import make


async def test_the_list_by_voice(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, _, board, _ = make(db, clock)
    shopping, journal = ShoppingList(db), UndoJournal(db)
    shopping.undo = journal
    inst.extras.append(shopping.instant)

    async def say(q: str, person: bool = True) -> str | None:
        return await inst.answer(q, person)

    assert await say("what's on my shopping list?") == "The shopping list is empty."
    assert await say("add milk, eggs and bread to the grocery list") == "Added milk, eggs and bread. 3 on the list."
    assert await say("Add to the grocery list: coffee") == "Added coffee. 4 on the list."  # the kitchen tile
    assert await say("put Milk on my shopping list") == "Already on the list: Milk."
    assert await say("take eggs off the shopping list") == "Took off eggs."
    assert await say("remove salsa from the grocery list") == "Salsa isn't on the list."
    assert await say("what's on the grocery list") == "On the list: milk, bread and coffee."
    assert (await say("clear my shopping list")).startswith("Cleared milk, bread and coffee.")
    assert ShoppingList(db).items() == []
    assert (await journal.undo())["undone"]
    assert not board.added  # groceries never land on the task board
    assert await say("add bananas to the grocery list", person=False) is None
    assert ShoppingList(db).items() == ["milk", "bread", "coffee"]


async def test_asking_about_the_list(db) -> None:  # type: ignore[no-untyped-def]
    shopping = ShoppingList(db)

    async def say(q: str) -> str | None:
        out = await shopping.instant(q, True)
        return out[0] if out else None

    assert await say("add to the grocery list milk") == "Added milk. 1 on the list."
    assert await say("add mac and cheese and eggs to the grocery list") == "Added mac and cheese and eggs. 3 on the list."
    assert shopping.items() == ["milk", "mac and cheese", "eggs"]
    assert await say("is the milk on my shopping list?") == "Yes, milk is on the list."
    assert await say("do I have coffee on the grocery list") == "No, coffee is not on the list."
    assert await say("are eggs and coffee on the grocery list") == "Eggs yes, coffee no."
    assert await say("how many things are on my shopping list") == "3 things on the list."
    assert await say("what do I need from the store?") == "On the list: milk, mac and cheese and eggs."
    assert await say("anything on the shopping list") == "On the list: milk, mac and cheese and eggs."
    assert await say("take the eggs off my shopping list") == "Took off eggs."
    assert await say("remove the milk from the grocery list") == "Took off milk."


async def test_the_model_tool(db) -> None:  # type: ignore[no-untyped-def]
    registry, shopping = ToolRegistry(), ShoppingList(db)
    register_shopping_tools(registry, shopping)
    run = registry.get("shopping_list").handler
    assert await run({"action": "add", "items": ["oats"]}, None) == {"items": ["oats"]}
    assert "error" in await run({"action": "remove"}, None)
    assert await run({"action": "clear"}, None) == {"items": []}


async def test_undo_says_which_items_changed(db) -> None:  # type: ignore[no-untyped-def]
    # the phone's notice and "undo" both read the journal label, so it has to name the items
    shop, journal = ShoppingList(db), UndoJournal(db)
    shop.undo = journal
    await shop.change(shop.add, ["milk", "eggs"])
    assert journal.last()["label"] == "addition of milk and eggs to the list"
    await shop.change(shop.remove, ["milk"])
    assert journal.last()["label"] == "removal of milk from the list"
    assert (await journal.undo())["text"] == "Done. I took back the removal of milk from the list."
    assert shop.items() == ["milk", "eggs"]
