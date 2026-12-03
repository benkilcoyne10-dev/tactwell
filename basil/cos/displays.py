"""The big curved monitor: notice it connecting to DUMMY and put Basil's window on it, full screen; move it back when
it's unplugged (the user, Nov 28: "adjust to its size when connected to it through HDMI").

``monitors()`` lists the screens Windows knows (user32 through ctypes, nothing installed); ``plan`` decides, from the
screens before and after a change, where Basil's window should go; ``move_window`` puts a window on a screen and
maximizes it there. Only Basil's own window is ever moved, and only when the set of screens changes, so a window the user
drags himself stays where he put it. The HUD's wide layout (hud/src/wide.ts) takes over from the window's width.
"""
from __future__ import annotations

import asyncio
import logging
import sys
from typing import Any, Callable

log = logging.getLogger(__name__)

BIG_MIN_W = 2200  # the HUD's WIDE_MIN: a screen at least this wide gets the wide layout


def monitors() -> list[dict[str, Any]]:
    """Each screen: {x, y, w, h, primary}, in Windows' virtual-desktop pixels. Empty off Windows."""
    if sys.platform != "win32":
        return []
    import ctypes
    from ctypes import wintypes

    class MONITORINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                    ("dwFlags", wintypes.DWORD)]

    u = ctypes.windll.user32
    out: list[dict[str, Any]] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)
    def each(hmon: Any, _hdc: Any, _rect: Any, _lp: Any) -> bool:
        info = MONITORINFO()
        info.cbSize = ctypes.sizeof(MONITORINFO)
        if u.GetMonitorInfoW(hmon, ctypes.byref(info)):
            r = info.rcMonitor
            out.append({"x": r.left, "y": r.top, "w": r.right - r.left, "h": r.bottom - r.top,
                        "primary": bool(info.dwFlags & 1)})
        return True

    u.EnumDisplayMonitors(None, None, each, 0)
    return out


def _key(m: dict[str, Any]) -> tuple:
    return (m.get("x"), m.get("y"), m.get("w"), m.get("h"))


def big_screen(screens: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The screen Basil belongs on: the widest external (non-primary) screen, when one is there."""
    external = [m for m in screens if not m.get("primary")]
    return max(external, key=lambda m: (m["w"] * m["h"], m["w"]), default=None)


def plan(before: list[dict[str, Any]], after: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Where Basil's window goes after the screens changed, or None to leave it alone.

    Basil lives on the biggest screen. A bigger screen appeared → onto it ("connected"). The big one went away → onto
    the biggest that's left ("unplugged"). Nothing changed, or only a smaller screen came or went → None."""
    if {_key(m) for m in before} == {_key(m) for m in after}:
        return None
    was, now = _largest(before), _largest(after)
    if now is None or (was is not None and _key(now) == _key(was)):
        return None  # Basil's screen is still the biggest (e.g. the lid opened while the curved one is primary)
    why = "unplugged" if _key(now) in {_key(m) for m in before} else "connected"
    return {**now, "why": why}


def _largest(screens: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The biggest screen there is (the primary wins a tie): where Basil's window lives."""
    return max(screens, key=lambda m: (m["w"] * m["h"], m["w"], bool(m.get("primary"))), default=None)


def layout_for(screen: dict[str, Any]) -> str:
    """What the HUD will look like there, for the line Basil says: wide (three columns) or the usual layout."""
    return "wide" if int(screen.get("w") or 0) >= BIG_MIN_W else "standard"


APP_TITLE = "Basil"  # the installed app's window title, matched exactly (never a substring: VS Code on basil\ exists)


def basil_window(windows: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Basil's own app window: the visible window whose title is exactly "Basil", or None."""
    return next((w for w in windows if (w.get("title") or "").strip() == APP_TITLE), None)


def _says(target: dict[str, Any]) -> str:
    size = f"{target.get('w')}×{target.get('h')}"
    if target.get("why") == "connected":
        how = "the wide layout" if layout_for(target) == "wide" else "the usual layout"
        return f"On the big screen ({size}), with {how}."
    return f"The big screen's unplugged, so I'm back on the laptop ({size})."


class ScreenWatch:
    """Watches DUMMY's screens and moves Basil's window when the set changes (connect → onto it, unplug → back)."""

    def __init__(self, notifier: Any = None, read: Callable[[], list[dict[str, Any]]] | None = None,
                 list_windows: Callable[[], list[dict[str, Any]]] | None = None,
                 move: Callable[[int, dict[str, Any]], bool] | None = None) -> None:
        if list_windows is None:
            from .. import pc

            list_windows = pc.windows
        self.notifier = notifier
        self.read = read or monitors
        self.list_windows = list_windows
        self.move = move or move_window
        self.screens: list[dict[str, Any]] | None = None  # the last set seen; None until the first look
        self.last: dict[str, Any] | None = None  # the last move, for status
        self._task: asyncio.Task[Any] | None = None

    async def tick(self) -> str:
        """Look at the screens once; on a change, move Basil's window. Returns what was said (or "")."""
        now = self.read()
        before, self.screens = self.screens, now
        if before is None or not now:
            return ""  # the first look only learns the screens: a restart never yanks the window around
        target = plan(before, now)
        if target is None:
            return ""
        win = basil_window(self.list_windows())
        if win is None:
            return ""  # the app isn't open: the HUD's own width switch covers a browser tab
        if not self.move(int(win["hwnd"]), target):
            return ""
        said = _says(target)
        self.last = {"why": target["why"], "w": target.get("w"), "h": target.get("h"), "said": said}
        if self.notifier is not None:
            # recorded in the feed only: The user is at the desk looking at it, so no voice and no phone ping
            await self.notifier.notify("screens", said, speak=False, manual=True)
        return said

    def start(self, interval: float = 30.0) -> None:
        if sys.platform != "win32":
            return

        async def loop() -> None:
            while True:
                try:
                    await self.tick()
                except Exception:  # noqa: BLE001
                    log.exception("screen watch tick failed")
                await asyncio.sleep(interval)

        self._task = asyncio.get_running_loop().create_task(loop(), name="screen-watch")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)


def move_window(hwnd: int, screen: dict[str, Any]) -> bool:
    """Restore the window, place it on that screen, then maximize it there (so it fills that screen, not the first)."""
    if sys.platform != "win32" or not hwnd:
        return False
    import ctypes

    u = ctypes.windll.user32
    u.ShowWindow(hwnd, 9)  # SW_RESTORE: a maximized window ignores a move
    ok = bool(u.SetWindowPos(hwnd, None, int(screen["x"]) + 40, int(screen["y"]) + 40,
                             max(800, int(screen["w"]) - 80), max(600, int(screen["h"]) - 80), 0x0004))  # SWP_NOZORDER
    u.ShowWindow(hwnd, 3)  # SW_MAXIMIZE
    return ok
