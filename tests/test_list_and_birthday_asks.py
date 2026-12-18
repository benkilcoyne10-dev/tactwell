"""More ways to ask about the shopping list and a birthday, and "remind me about this" goes to the model."""
from datetime import date

from basil.cos.instant import _REMIND, _THEIR_BIRTHDAY
from basil.cos.shopping import ShoppingList


async def test_shopping_questions(db):  # type: ignore[no-untyped-def]
    shop = ShoppingList(db)
    shop.today = lambda: date(2026, 12, 14)
    await shop.instant("add eggs and milk to the shopping list", True)
    assert await shop.instant("do I have milk on the list?", True) == ("Yes, milk is on the list.", "shopping_read")
    assert (await shop.instant("is milk on my list", True))[0] == "Yes, milk is on the list."
    assert (await shop.instant("what was the first thing on my shopping list", True))[0] == "First on the list: eggs."
    assert (await shop.instant("when did I add milk", True))[0] == "You added milk today."
    shop.today = lambda: date(2026, 12, 15)
    assert (await shop.instant("when did I add milk to the list", True))[0] == "You added milk yesterday."
    shop.today = lambda: date(2026, 12, 20)
    assert (await shop.instant("when did we put eggs on the shopping list", True))[0] == \
        "You added eggs on Monday, December 14."
    # not on the list: it may be a task or a memory, so the model's
    assert await shop.instant("when did I add the dentist", True) is None
    assert await shop.instant("is call the landlord on my list", True) is None


def test_their_birthday_wordings():
    for said in ("when is Nia's birthday", "how many days until Nia's birthday", "how long until my mom's birthday"):
        assert _THEIR_BIRTHDAY.match(said), said
    assert _THEIR_BIRTHDAY.match("how long until my mom's birthday").group("who") == "my mom"


def test_remind_me_about_this_is_the_models():
    def parsed(text: str):  # type: ignore[no-untyped-def]
        return next((m for rx in _REMIND if (m := rx.match(text))), None)

    for said in ("remind me about this in an hour", "remind me in an hour about that", "remind me about it tomorrow"):
        assert parsed(said) is None, said
    assert parsed("remind me about this week's rent tomorrow")["what"] == "this week's rent"
