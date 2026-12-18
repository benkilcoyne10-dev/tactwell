"""A typed or spoken PIN never lands in Basil's history (security review, SR19)."""
import pytest

from basil.db import Database
from basil.memory.store import MemoryStore
from basil.security import mask_pin


@pytest.mark.parametrize("said, kept", [
    ("unlock the front door, pin 4821", "unlock the front door, pin ••••"),
    ("my PIN is 4 8 2 1.", "my PIN is ••••."),
    ("pin code: 482193", "pin code: ••••"),
    ("the passcode is four eight two one", "the passcode is ••••"),
    ("4821", "••••"),
    ("yes, 4821.", "yes, ••••."),
    ("confirm four eight two one", "confirm ••••"),
])
def test_pin_is_masked(said, kept):
    assert mask_pin(said) == kept


@pytest.mark.parametrize("said", [
    "what happened in 2026?",
    "set a timer for 1500 seconds",
    "pin that to today",
    "call 651 555 0100 tomorrow",
    "yes",
    "I need one of the two or three four-packs",
    "",
])
def test_other_numbers_stay(said):
    assert mask_pin(said) == said


def test_history_stores_the_masked_words():
    memory = MemoryStore(Database(":memory:"))
    memory.log_episode("default", "user", "open the garage, pin 4821")
    assert memory.recent_episodes(1)[0]["content"] == "open the garage, pin ••••"
