""""Take milk off the list" and "did I add eggs", only for what is on the shopping list."""
from basil.cos.shopping import ShoppingList


async def test_without_naming_the_list(db) -> None:  # type: ignore[no-untyped-def]
    shop = ShoppingList(db)
    await shop.instant("add milk and eggs to the shopping list", True)

    async def say(said: str, person: bool = True):  # type: ignore[no-untyped-def]
        out = await shop.instant(said, person)
        return out[0] if out else None

    assert await say("did i add eggs") == "Yes, eggs is on the list."
    assert await say("did i add the dentist appointment") is None
    assert await say("take rent off my list") is None
    assert await say("take milk off the list", person=False) is None
    assert await say("take milk off the list") == "Took off milk."
    assert shop.items() == ["eggs"]
    assert await say("remove eggs from my list") == "Took off eggs."
    assert await say("did i add eggs") is None
