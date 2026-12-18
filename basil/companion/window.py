"""The helper program: ``python -m basil.companion <url> <folder>``, started and stopped by the server (``host``).

It registers the hotkey, keeps one small hidden window ready (Windows' own WebView2 showing the server's /beside page)
and, when the hotkey is pressed: looks once at what's in front (``look``), shows itself on that screen, and gives the
focus back when it closes. It says nothing to the network itself. Lines of JSON on stdin are settings from the server;
lines on stdout are what happened. When stdin closes, the server is gone and so is this.
"""
from __future__ import annotations

import ctypes
import json
import logging
import os
import platform
import queue
import sys
import threading
import time
import webbrowser
import winreg
from collections.abc import Callable
from ctypes import wintypes as w
from typing import Any

from . import look, rules
from .com import HRESULT, P, Com, ComError, borrowed, callback

log = logging.getLogger(__name__)
WIDTH, FIRST_HEIGHT, MARGIN = 408, 168, 24  # in the page's own pixels, before display scaling
TOP = 0.12           # how far down the screen the window starts; it grows downward, so the text box never moves
FOCUS_WAIT_S = 0.12  # at most this long to learn which part has the focus before the window may take it

WM_DESTROY, WM_ACTIVATE, WM_CLOSE, WM_TIMER, WM_HOTKEY, WM_APP = 0x02, 0x06, 0x10, 0x113, 0x312, 0x8000
WS_POPUP, WS_CLIPCHILDREN, WS_EX_TOPMOST, WS_EX_TOOLWINDOW = 0x80000000, 0x02000000, 0x8, 0x80
MOD_NOREPEAT = 0x4000
RETRY, WATCH, WARM = 1, 2, 3  # timers
CLIENT = "{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"  # WebView2's own id with Microsoft's updater

user32 = ctypes.WinDLL("user32", use_last_error=True)
dwmapi, shcore, shell32, gdi32 = (ctypes.WinDLL(n) for n in ("dwmapi", "shcore", "shell32", "gdi32"))
kernel32 = ctypes.WinDLL("kernel32")
LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
user32.DefWindowProcW.argtypes, user32.DefWindowProcW.restype = [w.HWND, w.UINT, w.WPARAM, w.LPARAM], LRESULT
user32.CreateWindowExW.restype = w.HWND
user32.CreateWindowExW.argtypes = [w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD, *[ctypes.c_int] * 4, w.HWND, P, P, P]
user32.GetForegroundWindow.restype = w.HWND
user32.MonitorFromWindow.restype = user32.MonitorFromPoint.restype = P
user32.MonitorFromWindow.argtypes, user32.MonitorFromPoint.argtypes = [w.HWND, w.DWORD], [w.POINT, w.DWORD]
user32.SetWindowPos.argtypes = [w.HWND, w.HWND, *[ctypes.c_int] * 4, w.UINT]
user32.PostMessageW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
user32.SetTimer.argtypes, user32.KillTimer.argtypes = [w.HWND, ctypes.c_size_t, w.UINT, P], [w.HWND, ctypes.c_size_t]
user32.SetProcessDpiAwarenessContext.argtypes = [P]
kernel32.GetModuleHandleW.restype, kernel32.GetModuleHandleW.argtypes = P, [w.LPCWSTR]
gdi32.CreateSolidBrush.restype = P


class MonitorInfo(ctypes.Structure):
    _fields_ = [("cbSize", w.DWORD), ("rcMonitor", w.RECT), ("rcWork", w.RECT), ("dwFlags", w.DWORD)]


class WndClass(ctypes.Structure):
    _fields_ = [("style", w.UINT), ("proc", WNDPROC), ("cls", ctypes.c_int), ("wnd", ctypes.c_int), ("inst", P),
                ("icon", P), ("cursor", P), ("brush", P), ("menu", w.LPCWSTR), ("name", w.LPCWSTR)]


class Color(ctypes.Structure):
    _fields_ = [("a", ctypes.c_ubyte), ("r", ctypes.c_ubyte), ("g", ctypes.c_ubyte), ("b", ctypes.c_ubyte)]


def say(event: str, **data: Any) -> None:
    sys.stdout.write(json.dumps({"event": event, **data}) + "\n")
    sys.stdout.flush()


def webview_dll() -> str:
    """Where Windows keeps the WebView2 it ships and updates. "" when this PC has none."""
    machine = platform.machine().lower()
    arch = "arm64" if "arm" in machine else "x64" if sys.maxsize > 2 ** 32 else "x86"
    for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            with winreg.OpenKey(root, rf"SOFTWARE\Microsoft\EdgeUpdate\ClientState\{CLIENT}", 0,
                                winreg.KEY_READ | winreg.KEY_WOW64_32KEY) as key:
                folder = str(winreg.QueryValueEx(key, "EBWebView")[0])
        except OSError:
            continue
        path = os.path.join(folder, "EBWebView", arch, "EmbeddedBrowserWebView.dll")
        if os.path.isfile(path):
            return path
    return ""


# ---------------------------------------------------------------- screens
def monitor_of(hwnd: int | None) -> int:
    if hwnd and look.class_of(hwnd) not in look.SHELL:
        return user32.MonitorFromWindow(hwnd, 2)
    point = w.POINT()
    user32.GetCursorPos(ctypes.byref(point))
    return user32.MonitorFromPoint(point, 2)


def monitor_info(monitor: int) -> MonitorInfo:
    info = MonitorInfo(cbSize=ctypes.sizeof(MonitorInfo))
    user32.GetMonitorInfoW(P(monitor), ctypes.byref(info))
    return info


def scale_of(monitor: int) -> float:
    x, y = w.UINT(96), w.UINT(96)
    shcore.GetDpiForMonitor(P(monitor), 0, ctypes.byref(x), ctypes.byref(y))
    return (x.value or 96) / 96


def place(work: tuple[int, int, int, int], scale: float, height: int) -> tuple[int, int, int, int]:
    """(left, top, width, height) on a screen's free area: the right side, near the top, never off it."""
    left, top, right, bottom = work
    gap = round(MARGIN * scale)
    wide = min(round(WIDTH * scale), right - left - 2 * gap)
    y = top + round((bottom - top) * TOP)
    return right - gap - wide, y, wide, min(round(height * scale), bottom - gap - y)


def full_screen(hwnd: int | None) -> bool:
    """A game, a film or a presentation: the window in front covers its whole screen, or Windows says so."""
    state = ctypes.c_int(0)
    shell32.SHQueryUserNotificationState(ctypes.byref(state))
    if state.value in (3, 4):  # a full-screen game; presentation mode
        return True
    if not hwnd or look.class_of(hwnd) in look.SHELL:
        return False
    rect, screen = w.RECT(), monitor_info(user32.MonitorFromWindow(hwnd, 2)).rcMonitor
    user32.GetWindowRect(hwnd, ctypes.byref(rect))
    # a maximized window overhangs the sides or stops at the taskbar; full screen is exactly the monitor
    return (rect.left, rect.top, rect.right, rect.bottom) == (screen.left, screen.top, screen.right, screen.bottom)


# ---------------------------------------------------------------- the window
class Beside:
    def __init__(self, url: str, folder: str) -> None:
        self.url, self.folder = url, folder
        self.origin = "/".join(url.split("/")[:3]) + "/"
        self.jobs: queue.Queue[Callable[[], None]] = queue.Queue()
        self.hotkey, self.blocked = "", []
        self.visible = self.ready = self.hold = False
        self.back_to = 0
        self.looks = 0
        self.height = FIRST_HEIGHT
        self.monitor = 0
        self.env = self.controller = self.web = Com(None)
        self._proc = WNDPROC(self._on_message)
        cls = WndClass(proc=self._proc, inst=kernel32.GetModuleHandleW(None), name="BesideWindow",
                       brush=gdi32.CreateSolidBrush(0x151211))  # --color-panel, so nothing flashes white
        user32.RegisterClassW(ctypes.byref(cls))
        self.hwnd = user32.CreateWindowExW(WS_EX_TOPMOST | WS_EX_TOOLWINDOW, "BesideWindow", "Right beside you",
                                           WS_POPUP | WS_CLIPCHILDREN, 0, 0, WIDTH, FIRST_HEIGHT, None, None, cls.inst, None)
        for attribute, value in ((33, 2), (34, 0x00272220), (20, 1)):  # round corners, a hairline edge, dark
            dwmapi.DwmSetWindowAttribute(self.hwnd, attribute, ctypes.byref(ctypes.c_int(value)), 4)

    def on_main(self, job: Callable[[], None]) -> None:
        """Windows and the web view belong to one thread: run this there."""
        self.jobs.put(job)
        user32.PostMessageW(self.hwnd, WM_APP, 0, 0)

    # ------------------------------------------------------------ the page
    def load(self) -> None:
        dll = webview_dll()
        if not dll:
            raise OSError("Windows' WebView2 isn't on this PC. Windows Update installs it.")
        # shortcut: calls the runtime the way Microsoft's own WebView2Loader.dll does, through an export Microsoft
        # doesn't document; if a runtime update changes it, ship WebView2Loader.dll (about 160 KB, BSD licence) instead
        make = ctypes.WinDLL(dll).CreateWebViewEnvironmentWithOptionsInternal
        make.argtypes, make.restype = [ctypes.c_bool, ctypes.c_int, w.LPCWSTR, P, P], HRESULT
        hr = make(True, 0, self.folder, None, callback(self._on_env, HRESULT))
        if hr < 0:
            raise OSError(f"The small window couldn't start (0x{hr & 0xFFFFFFFF:08X}).")

    def _on_env(self, hr: int, env: int) -> None:
        if hr < 0 or not env:
            return self.fail(f"The small window couldn't start (0x{hr & 0xFFFFFFFF:08X}).")
        self.env = borrowed(env)
        self.env.call(3, self.hwnd, callback(self._on_controller, HRESULT), types=(w.HWND, P))

    def _on_controller(self, hr: int, controller: int) -> None:
        if hr < 0 or not controller:
            return self.fail(f"The small window couldn't start (0x{hr & 0xFFFFFFFF:08X}).")
        self.controller = borrowed(controller)
        self.web = self.controller.get(25)
        try:
            self.controller.query("{C979903E-D4CA-4228-92EB-47EE3FA96EAB}").call(27, Color(255, 0x11, 0x12, 0x15),
                                                                                  types=(Color,))
        except ComError:
            log.debug("no background colour on this WebView2", exc_info=True)
        options = self.web.get(3)
        for slot in (10, 12, 14, 16, 18):  # no status bar, developer tools, browser menus, host objects or zoom
            options.call(slot, 0, types=(w.BOOL,))
        for slot, handler in ((7, self._on_going), (15, self._on_loaded), (23, self._on_permission),
                              (25, self._on_crash), (34, self._on_page), (44, self._on_link)):
            self.web.call(slot, callback(handler), ctypes.byref(ctypes.c_longlong()), types=(P, P))
        self.controller.call(4, 0, types=(w.BOOL,))
        self.fit()
        self.go()

    def go(self) -> None:
        self.web.call(5, self.url, types=(w.LPCWSTR,))

    def _on_going(self, _web: int, args: int) -> None:
        event = borrowed(args)
        if not event.text(3, bstr=False).startswith(self.origin):  # this window only ever shows the app's own page
            event.call(8, 1, types=(w.BOOL,))

    def _on_loaded(self, _web: int, args: int) -> None:
        if not borrowed(args).number(3):  # the server isn't up yet, or is restarting
            user32.SetTimer(self.hwnd, RETRY, 2000, None)

    def _on_permission(self, _web: int, args: int) -> None:
        event = borrowed(args)
        mic = event.number(4) == 1 and event.text(3, bstr=False).startswith(self.origin)
        event.call(7, 1 if mic else 2, types=(ctypes.c_int,))  # the mic, for the app's own page; nothing else

    def _on_link(self, _web: int, args: int) -> None:
        """A link in an answer the person clicks opens in their own browser, never in a second window here."""
        event = borrowed(args)
        event.call(6, 1, types=(w.BOOL,))
        url = event.text(3, bstr=False)
        if event.number(8) and url.startswith(("https://", "http://")):
            webbrowser.open(url)

    def _on_crash(self, _web: int, _args: int) -> None:
        self.fail("The small window stopped.")

    def fail(self, why: str) -> None:
        say("failed", why=why)
        user32.PostQuitMessage(3)

    def tell(self, **data: Any) -> None:
        if self.web:
            self.web.call(32, json.dumps(data), types=(w.LPCWSTR,))

    def _on_page(self, _web: int, args: int) -> None:
        event = borrowed(args)
        if not event.text(3, bstr=False).startswith(self.origin):
            return
        data = json.loads(event.text(4, bstr=False))
        kind = data.get("type")
        if kind == "ready":
            if not self.ready:
                self.warm()
            self.ready = True
            say("ready")
        elif kind == "painted":
            say("opened", at=time.perf_counter())
        elif kind == "once":  # "read it this once": only the window the hotkey was pressed over, only now
            self.read_once()
        elif kind == "close":
            self.close()
        elif kind == "hold":  # there's an answer to read: stay when the person clicks back into their app
            self.hold = bool(data.get("on"))
        elif kind == "size":
            self.height = max(80, min(4000, int(data.get("height") or 0)))
            if self.visible:
                self.fit()

    # ------------------------------------------------------------ open and close
    def fit(self) -> None:
        monitor = self.monitor or monitor_of(None)
        work = monitor_info(monitor).rcWork
        x, y, wide, high = place((work.left, work.top, work.right, work.bottom), scale_of(monitor), self.height)
        user32.SetWindowPos(self.hwnd, w.HWND(-1), x, y, wide, high, 0x0010)  # on top, without taking the focus
        if self.controller:
            self.controller.call(6, w.RECT(0, 0, wide, high), types=(w.RECT,))

    def cloak(self, on: bool) -> None:
        dwmapi.DwmSetWindowAttribute(self.hwnd, 13, ctypes.byref(ctypes.c_int(on)), 4)

    def warm(self) -> None:
        """Draw once where nobody can see it (cloaked, without the focus), so the first real open isn't the slow one."""
        self.cloak(True)
        self.controller.call(4, 1, types=(w.BOOL,))
        self.fit()
        user32.ShowWindow(self.hwnd, 4)
        user32.SetTimer(self.hwnd, WARM, 700, None)

    def warmed(self) -> None:
        user32.KillTimer(self.hwnd, WARM)
        if not self.visible:
            user32.ShowWindow(self.hwnd, 0)
            self.controller.call(4, 0, types=(w.BOOL,))
        self.cloak(False)

    def press(self) -> None:
        """The hotkey."""
        front = user32.GetForegroundWindow() or 0
        if self.visible and front == self.hwnd:
            return self.close()
        if not self.ready or full_screen(front):
            return
        self.looks += 1
        this = self.looks
        no = look.allowed(front, self.blocked)
        if no is None:
            look.start(front, lambda got: self.on_main(lambda: self.seen(this, got))).wait(FOCUS_WAIT_S)
        self.back_to, self.monitor, self.hold = front, monitor_of(front), False
        if self.controller:
            self.controller.call(4, 1, types=(w.BOOL,))
        self.visible = True
        self.warmed()
        self.fit()
        user32.ShowWindow(self.hwnd, 5)
        user32.SetForegroundWindow(self.hwnd)
        self.controller.call(12, 0, types=(ctypes.c_int,))  # the keyboard goes to the page
        work = monitor_info(self.monitor).rcWork
        room = (work.bottom - work.top) / scale_of(self.monitor) * (1 - TOP) - MARGIN
        self.tell(type="open", room=round(room), hotkey=self.hotkey, look=no, reading=no is None)
        user32.SetTimer(self.hwnd, WATCH, 500, None)

    def read_once(self) -> None:
        if not self.visible or not user32.IsWindow(self.back_to):
            return
        self.looks += 1
        this = self.looks
        no = look.allowed(self.back_to, self.blocked, once=True)
        if no is not None:
            return self.tell(type="look", look=no)
        self.tell(type="reading")
        look.start(self.back_to, lambda got: self.on_main(lambda: self.seen(this, got)))

    def seen(self, this: int, got: dict[str, Any]) -> None:
        if this == self.looks and self.visible:  # a look that came back after the window closed is dropped
            self.tell(type="look", look=got)

    def close(self, give_back: bool = True) -> None:
        if not self.visible:
            return
        self.visible = False
        self.looks += 1
        user32.KillTimer(self.hwnd, WATCH)
        self.tell(type="closed")  # the page forgets what it was shown
        if give_back and user32.GetForegroundWindow() == self.hwnd and user32.IsWindow(self.back_to):
            user32.SetForegroundWindow(self.back_to)
        user32.ShowWindow(self.hwnd, 0)
        self.controller.call(4, 0, types=(w.BOOL,))
        say("closed", at=time.perf_counter())

    # ------------------------------------------------------------ settings from the server
    def set_hotkey(self, wanted: str, own_choice: bool) -> None:
        """Take the hotkey only when nothing else has it. A choice that's taken leaves the old one working."""
        for text in ([wanted] if own_choice else rules.DEFAULT_KEYS):
            if text == self.hotkey:
                return say("hotkey", hotkey=text, ok=True)
            mods, key = rules.parse_hotkey(text)
            fresh = 2 if self.hotkey and self._slot == 1 else 1
            if user32.RegisterHotKey(self.hwnd, fresh, mods | MOD_NOREPEAT, key):
                if self.hotkey:
                    user32.UnregisterHotKey(self.hwnd, self._slot)
                self.hotkey, self._slot = text, fresh
                return say("hotkey", hotkey=text, ok=True)
        say("hotkey", hotkey=self.hotkey, ok=False, wanted=wanted)

    _slot = 1

    def order(self, data: dict[str, Any]) -> None:
        if "blocked" in data:
            self.blocked = [str(b) for b in data["blocked"]]
        if "hotkey" in data:
            self.set_hotkey(str(data["hotkey"]), bool(data.get("own_choice")))

    # ------------------------------------------------------------ Windows messages
    def _on_message(self, hwnd: int, message: int, wparam: int, lparam: int) -> int:
        try:
            if message == WM_HOTKEY:
                self.press()
                return 0
            if message == WM_APP:
                while not self.jobs.empty():
                    self.jobs.get()()
                return 0
            if message == WM_TIMER and wparam == RETRY:
                user32.KillTimer(hwnd, RETRY)
                self.go()
                return 0
            if message == WM_TIMER and wparam == WARM:
                self.warmed()
                return 0
            if message == WM_TIMER and wparam == WATCH:
                front = user32.GetForegroundWindow() or 0
                if front != self.hwnd and (not self.hold or full_screen(front)):
                    self.close(give_back=False)
                return 0
            if message == WM_CLOSE:
                self.close()
                return 0
            if message == WM_DESTROY:
                user32.PostQuitMessage(0)
                return 0
        except Exception:  # noqa: BLE001 - one bad moment never takes the hotkey down
            log.exception("the small window had a problem")
            return 0
        return int(user32.DefWindowProcW(hwnd, message, wparam, lparam))


def main(argv: list[str]) -> int:
    url, folder = argv
    logging.basicConfig(level=logging.INFO, stream=sys.stderr)
    user32.SetProcessDpiAwarenessContext(P(-4))  # each screen at its own scaling
    ctypes.WinDLL("ole32").CoInitializeEx(None, 2)
    beside = Beside(url, folder)

    def listen() -> None:
        for line in sys.stdin:
            try:
                data = json.loads(line)
            except ValueError:
                continue
            beside.on_main(lambda data=data: beside.order(data))
        user32.PostMessageW(beside.hwnd, 0x12, 0, 0)  # the server is gone: WM_QUIT

    threading.Thread(target=listen, daemon=True).start()
    try:
        beside.load()
    except OSError as exc:
        say("failed", why=str(exc))
        return 3
    message = w.MSG()
    while user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
        user32.TranslateMessage(ctypes.byref(message))
        user32.DispatchMessageW(ctypes.byref(message))
    code = int(message.wParam)
    if beside.controller:
        beside.controller.call(24)
    return code
