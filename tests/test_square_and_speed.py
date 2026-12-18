"""Two everyday phrasings that reached the model."""
import pytest

from tests.test_instant import make


@pytest.mark.parametrize("said, answer", [
    ("what's the square of 12", "144"),
    ("how fast is 100 km per hour in miles", "62"),
])
async def test_square_and_speed(db, clock, said, answer):
    inst, *_ = make(db, clock)
    out = await inst.answer(said, person=True)
    assert out and answer in str(out)
