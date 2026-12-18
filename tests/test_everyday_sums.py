import pytest

from tests.test_instant import make


@pytest.mark.parametrize("said, answer", [
    ("what time should I leave to get there by 5 if it takes 25 minutes", "Leave by 4:35."),
    ("when do I need to leave to be there at 5:30 pm if the drive is 40 minutes", "Leave by 4:50 PM."),
    ("if it takes 2 hours, what time should I leave to get there by 1 pm", "Leave by 11:00 AM."),
    ("if I save 20 dollars a week how much in a year", "$1,040."),
    ("if I save $5.50 a day, how much will I have in 2 years", "$4,015."),
    ("if I put away 100 bucks a month what's that in a year", "$1,200."),
])
async def test_sums(db, clock, said, answer):
    clock.freeze(clock.now().replace(hour=10, minute=0, second=0, microsecond=0))
    inst, *_ = make(db, clock)
    out = await inst.answer(said, person=True)
    assert out and answer in str(out)


@pytest.mark.parametrize("said", [
    "what time should I leave for the airport",
    "if I save 20 dollars a week should I invest it",
])
async def test_judgment_calls_go_to_the_model(db, clock, said):
    inst, *_ = make(db, clock)
    assert await inst.answer(said, person=True) is None
