from __future__ import annotations

import pytest

from basil.cos.barbell import instant


@pytest.mark.parametrize("said,reply", [
    ("what plates do i need for 225?", "225 is the bar with two 45s on each side."),
    ("plates for 135 pounds", "135 is the bar with a 45 on each side."),
    ("how do i load 190", "190 is the bar with a 45, a 25 and a 2.5 on each side."),
    ("what plates for 45", "That's the empty 45 pound bar."),
    ("plates for 30", "That's under the 45 pound bar."),
    ("plates for 227", "227 won't load evenly. 225 is the closest under it, 230 the next one up."),
    ("how much is two 45s and a 25 on each side", "With the 45 pound bar that's 275 pounds."),
    ("what's 2 45s on each side?", "With the 45 pound bar that's 225 pounds."),
    ("what's a 45 per side", "With the 45 pound bar that's 135 pounds."),
    ("what's my one rep max for 185 for 5", "185 for 5 works out to about 212 pounds for one."),
    ("one rep max from 225 x 1", "225 for 1 works out to about 225 pounds for one."),
    ("what's my 1 rep max for 100 for 30 reps", "I only estimate a max from 1 to 12 reps."),
    ("what's 80 percent of my 275 max", "That's 220 pounds."),
    ("what's 85% of a 315 pound max?", "That's 267.75 pounds. Closest to load is 270."),
    ("what's 3 sets of 10 at 135 pounds total", "That's 4,050 pounds over 30 reps."),
    ("what's my total volume for 5 sets of 5 at 225", "That's 5,625 pounds over 25 reps."),
])
async def test_barbell(said: str, reply: str) -> None:
    assert await instant(said, True) == (reply, "barbell")


@pytest.mark.parametrize("said", [
    "what plates for 100 kilos", "what's on my plate", "what's 30 on each side", "what's my one rep max",
    "how do i load the dishwasher", "add plates for 225 to my list",
    "what's 80 percent of 275", "log 3 sets of 10 at 135", "5 sets of 5 at 225", "3 sets of 10 at 60 kilos",
])
async def test_not_barbell(said: str) -> None:
    assert await instant(said, True) is None
