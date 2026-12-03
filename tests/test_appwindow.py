"""Basil full screen on the PC (basil/appwindow.py): F11 only in Basil's window, and only when it isn't full."""
from __future__ import annotations

from basil import appwindow


class Fake:
    def __init__(self, hwnd=7, covers=False, front=True, appears_after=0):
        self.hwnd, self.covers, self.can_front = hwnd, covers, front
        self.waits, self.appears_after, self.pressed = 0, appears_after, 0

    def find(self):
        self.waits += 1
        return self.hwnd if self.waits > self.appears_after else 0

    def covers_screen(self, hwnd):
        return self.covers

    def front(self, hwnd):
        return self.can_front

    def press_f11(self):
        self.pressed += 1


def _run(fake, wait_s=5.0):
    t = [0.0]

    def sleep(s):
        t[0] += s

    return appwindow.fill_screen(wait_s, windows=fake, sleep=sleep, clock=lambda: t[0])


def test_waits_for_the_window_then_goes_full_screen():
    fake = Fake(appears_after=3)
    assert _run(fake) == "full"
    assert fake.pressed == 1


def test_never_toggles_a_full_screen_window_back():
    fake = Fake(covers=True)
    assert _run(fake) == "already"
    assert fake.pressed == 0


def test_no_key_goes_to_another_window():
    fake = Fake(front=False)
    assert _run(fake) == "not in front"
    assert fake.pressed == 0


def test_gives_up_when_basil_never_opens():
    fake = Fake(hwnd=0)
    assert _run(fake) == "no window"
    assert fake.pressed == 0
