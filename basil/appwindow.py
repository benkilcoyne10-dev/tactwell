"""Put the Basil app window on the PC in full screen, with no Windows taskbar under it.

The user, 2026-11-29: "I dont want to see the start toolbar at the bottom of the screen I want BASIL full screen". Chrome
has no way to open an installed app already full screen while Chrome is running, so this presses F11 in Basil's
window, and only there: F11 goes out only when that window is in front and doesn't already cover the screen
(F11 toggles, so pressing it twice would undo it). F11 again leaves full screen.

``python -m basil.appwindow`` does it for a window that's already open.
"""
from __future__ import annotations

import ctypes
import sys
import time
from typing import Any, Callable

from .brand import NAME

TITLE = NAME  # the browser window is titled by the page
CHROME_CLASS = "Chrome_WidgetWin_1"
VK_F11, VK_MENU, KEYUP = 0x7A, 0x12, 0x0002


class Windows:
    """The few user32 calls used, kept apart so tests can stand in for them."""

    def __init__(self) -> None:
        from ctypes import wintypes

        self._w = wintypes
        self._u = ctypes.WinDLL("user32", use_last_error=True)
        self._u.FindWindowW.restype = wintypes.HWND
        self._u.GetForegroundWindow.restype = wintypes.HWND
        self._u.MonitorFromWindow.restype = wintypes.HANDLE

    def find(self) -> int:
        return self._u.FindWindowW(CHROME_CLASS, TITLE) or 0

    def covers_screen(self, hwnd: int) -> bool:
        w = self._w

        class Info(ctypes.Structure):
            _fields_ = [("cbSize", w.DWORD), ("rcMonitor", w.RECT), ("rcWork", w.RECT), ("dwFlags", w.DWORD)]

        rect, info = w.RECT(), Info()
        info.cbSize = ctypes.sizeof(Info)
        self._u.GetWindowRect(w.HWND(hwnd), ctypes.byref(rect))
        self._u.GetMonitorInfoW(self._u.MonitorFromWindow(w.HWND(hwnd), 2), ctypes.byref(info))
        m = info.rcMonitor
        # a maximized window overhangs the sides but stops at the taskbar; full screen is exactly the monitor
        return (rect.left, rect.top, rect.right, rect.bottom) == (m.left, m.top, m.right, m.bottom)

    def front(self, hwnd: int) -> bool:
        """Bring the window forward. An Alt tap first: Windows refuses a background process otherwise."""
        self._u.keybd_event(VK_MENU, 0, 0, 0)
        self._u.keybd_event(VK_MENU, 0, KEYUP, 0)
        if self._u.IsIconic(self._w.HWND(hwnd)):
            self._u.ShowWindow(self._w.HWND(hwnd), 9)  # SW_RESTORE
        self._u.SetForegroundWindow(self._w.HWND(hwnd))
        time.sleep(0.4)
        return (self._u.GetForegroundWindow() or 0) == hwnd

    def press_f11(self) -> None:
        self._u.keybd_event(VK_F11, 0, 0, 0)
        self._u.keybd_event(VK_F11, 0, KEYUP, 0)


def fill_screen(wait_s: float = 30.0, *, windows: Any = None, sleep: Callable[[float], Any] = time.sleep,
                clock: Callable[[], float] = time.monotonic) -> str:
    """"full", "already", "no window" or "not in front". Waits up to ``wait_s`` for the window to appear."""
    if windows is None:
        if sys.platform != "win32":
            return "no window"
        windows = Windows()
    end = clock() + wait_s
    while not (hwnd := windows.find()):
        if clock() >= end:
            return "no window"
        sleep(1.0)
    sleep(1.5)  # a window that just opened is still settling its size
    if windows.covers_screen(hwnd):
        return "already"
    if not windows.front(hwnd):
        return "not in front"
    windows.press_f11()
    return "full"


if __name__ == "__main__":
    print(fill_screen(wait_s=5.0))
