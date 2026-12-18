"""'Double 45', 'multiply 6 by 7', 'add 5 and 7'."""
from basil.cos.instant import _ORDERS
from tests.test_instant import make


async def test_spoken_sums(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    for said, plain in (("double 45", "45 times 2"), ("what's triple 12", "12 times 3"),
                        ("multiply 6 by 7", "6 times 7"), ("add 5 and 7", "5 plus 7"),
                        ("divide 100 by 8", "100 divided by 8"), ("subtract 4 from 10", "10 minus 4")):
        want = await inst.answer(plain, person=True)
        assert want and await inst.answer(said, person=True) == want, said
    for said in ("double check the oven", "add 5 and 7 to my list", "multiply 6"):
        assert not any(rx.match(said) for rx, _ in _ORDERS), said
