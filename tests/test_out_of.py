""""We're out of coffee" goes on the shopping list."""
from basil.cos.shopping import _ADD


def test_out_of():
    def what(said):
        return next((m["what"] for rx in _ADD if (m := rx.match(said))), None)

    assert what("we're out of coffee") == "coffee"
    assert what("we ran out of milk and eggs") == "milk and eggs"
    for talk in ("we're out of time", "we're out of the woods", "I'm out of ideas", "we're out of luck"):
        assert what(talk) is None, talk
