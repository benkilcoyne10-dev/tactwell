from __future__ import annotations

import pytest

from basil.cos.pace import instant


@pytest.mark.parametrize("said,reply", [
    ("what pace is a 24 minute 5k?", "That's 7:43 a mile."),
    ("what's my pace for 27:30 3 miles", "That's 9:10 a mile."),
    ("what pace do i need for a 1 hour 45 minute half marathon", "That's 8:01 a mile."),
    ("how long is 3 miles at 8:30 pace", "That's 25:30 at 8:30 a mile."),
    ("how long will a 10k take at a 9 minute mile", "That's 55:55 at 9:00 a mile."),
    ("what's 8:30 pace for 3 miles", "That's 25:30 at 8:30 a mile."),
    ("what's 7 miles per hour as a pace", "7 miles an hour is 8:34 a mile."),
    ("what pace is 6 mph", "6 miles an hour is 10:00 a mile."),
    ("what's 315 in kilos", "315 pounds is about 142.9 kilos."),
])
async def test_pace(said: str, reply: str) -> None:
    assert await instant(said, True) == (reply, "pace")


@pytest.mark.parametrize("said", [
    "what pace for a 5k", "how long is 3 miles", "what's 315 in euros", "what's 100 pounds in kilos",
    "how long is the drive at 8:30", "what's 0 mph as a pace",
])
async def test_not_pace(said: str) -> None:
    assert await instant(said, True) is None


@pytest.mark.parametrize("said,reply", [
    ("how fast is 7:30 mile in mph", "At 7:30 a mile that's 8 miles an hour."),
    ("what's an 8 minute mile in miles per hour?", "At 8:00 a mile that's 7.5 miles an hour."),
    ("how many laps is a mile", "That's about 4 laps of a 400 meter track."),
    ("how many laps is 2 miles on a 400 meter track", "That's about 8 laps of a 400 meter track."),
    ("how many laps is a 5k around the track", "That's about 12.5 laps of a 400 meter track."),
])
async def test_track(said: str, reply: str) -> None:
    assert await instant(said, True) == (reply, "pace")


@pytest.mark.parametrize("said", ["how many laps is a mile in the pool", "how many laps did i swim", "how fast is my internet in mph"])
async def test_not_track(said: str) -> None:
    assert await instant(said, True) is None


@pytest.mark.parametrize("said", ["what's 5k split pace for 20 minutes", "what's a 20 minute 5k pace"])
async def test_split_pace(said: str) -> None:
    assert await instant(said, True) == ("That's 6:26 a mile.", "pace")
