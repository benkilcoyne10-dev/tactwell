"""Plural "are" for things put away, "how much longer on the pasta", and "I got the milk"."""
from basil.cos.instant import _TIMER_LEFT
from basil.cos.putaway import _verb
from basil.cos.shopping import ShoppingList


def test_is_or_are():
    assert [_verb(t) for t in ("keys", "reading glasses", "passport", "bus pass", "lens")] == \
        ["are", "are", "is", "is", "is"]


def test_how_much_longer_on_a_named_timer():
    assert _TIMER_LEFT.match("how much longer on the pasta")["name3"] == "pasta"


async def test_i_got_it_takes_it_off(db):  # type: ignore[no-untyped-def]
    shop = ShoppingList(db)
    await shop.instant("add milk and eggs to the shopping list", True)
    assert await shop.instant("I got the milk", True) == ("Took off milk.", "shopping_remove")
    assert await shop.instant("I got a promotion", True) is None  # not listed: the model's
    assert shop.items() == ["eggs"]
