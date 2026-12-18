"""'Half a cup in tablespoons', 'a quarter of a mile in feet'."""
from tests.test_instant import make


async def test_part_of_a_unit(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    for said, want in (("what's half a cup in tablespoons", "Half a cup is 8 tablespoons."),
                       ("how many tablespoons in half a cup", "Half a cup is 8 tablespoons."),
                       ("how many minutes in half an hour", "Half an hour is 30 minutes."),
                       ("how many feet in a quarter of a mile", "A quarter of a mile is 1,320 feet."),
                       ("what's half a mile in feet", "Half a mile is 2,640 feet."),
                       ("how many ounces in a pound", "1 pound is 16 ounces."),
                       ("how many hours in a week", "1 week is 168 hours.")):
        assert await inst.answer(said, person=True) == want, said
