""""is tomorrow a weekday", "how many promises are open" and "what did I put on the shopping list", no model."""
from basil.cos.datequestions import _WEEKEND_NOW
from basil.cos.instant import _PROMISE_COUNT
from basil.cos.shopping import _READ


def test_wordings() -> None:
    assert _WEEKEND_NOW.match("is tomorrow a weekday").group("kind") == "weekday"
    assert _PROMISE_COUNT.match("how many promises are open")
    assert _PROMISE_COUNT.match("how many promises do I have")
    assert _READ.match("what did I put on the shopping list")
    assert _READ.match("what's on my shopping list")
