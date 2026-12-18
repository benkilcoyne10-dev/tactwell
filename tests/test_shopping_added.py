"""What went on the shopping list today or this week."""
from datetime import date

from basil.cos.shopping import ShoppingList


async def test_added_today_and_this_week(db):  # type: ignore[no-untyped-def]
    shop = ShoppingList(db)
    shop.today = lambda: date(2026, 12, 14)  # a Monday
    await shop.instant("add eggs to the shopping list", True)
    shop.today = lambda: date(2026, 12, 15)
    await shop.instant("add milk to the shopping list", True)
    ask = "what did I add to the shopping list"
    assert await shop.instant(f"{ask} today?", True) == ("Added today: milk.", "shopping_read")
    assert await shop.instant(f"{ask} this week", True) == ("Added this week: eggs and milk.", "shopping_read")
    shop.today = lambda: date(2026, 12, 21)
    assert (await shop.instant(f"{ask} this week", True))[0] == "Nothing on the list was added this week."
