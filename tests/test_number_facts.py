import pytest

from basil.cos.quicksums import answer


@pytest.mark.parametrize("said,reply", [
    ("what's 20 percent more than 80", "That's 96."),
    ("what's 80 plus 20 percent", "That's 96."),
    ("what's 45 minus 15 percent", "That's 38.25."),
    ("increase 50 by 10 percent", "That's 55."),
    ("is 2026 an even number", "Yes, 2026 is even."),
    ("is 7 even", "No, 7 is odd."),
    ("what's the next prime after 20", "That's 23."),
    ("what are the factors of 36", "1, 2, 3, 4, 6, 9, 12, 18, 36."),
    ("greatest common factor of 24 and 36", "That's 12."),
    ("least common multiple of 4 and 6", "That's 12."),
    ("what's 1010 in binary", "That's 10."),
    ("what is 255 in hex", "That's FF in hex."),
    ("what's the circumference of a circle with radius 5", "About 31.42."),
    ("what's the area of a circle with diameter 10", "About 78.54."),
    ("what's the perimeter of a 12 by 14 room", "That's 52 feet."),
    ("area of a circle with diameter 10", "About 78.54."),
    ("perimeter of a 12 by 14 room", "That's 52 feet."),
    ("tell me about the area of a circle with radius 2", None),
    ("how many cubic feet is 4 by 4 by 8", "That's 128 cubic feet."),
    ("how many square yards is 12 by 15", "That's 20 square yards."),
    ("how many cubic feet is 4 by 4", None),
    ("what are the factors of 0", None),
])
def test_number_facts(said: str, reply: str | None) -> None:
    assert answer(said) == reply
