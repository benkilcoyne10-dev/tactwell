""""How much battery does your laptop have" is answered in code."""

from basil.cos.power import ASKED


def test_laptop_battery_wording() -> None:
    assert ASKED.match("how much battery does your laptop have")
    assert not ASKED.match("how much battery does your phone have")
