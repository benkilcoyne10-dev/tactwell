"""Read what the person is looking at, once, when the hotkey is pressed: the selected text, else the window's text.

Windows UI Automation (what screen readers use), through ctypes. Anything in doubt is not read: a password field, a
private browser window, a blocked app, a window that takes too long to answer. Nothing is kept here.
"""
from __future__ import annotations

import ctypes
import logging
import threading
import time
from collections.abc import Callable
from ctypes import wintypes as w
from typing import Any

from . import rules
from .com import P, Com, ComError, create, guid

MAX_CHARS = 20_000
BUDGET_S = 2.0      # after this the answer is "couldn't read it"
WAKE_S = 0.35       # a browser builds its text for UI Automation only once somebody asks
SHELL = frozenset({"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd", "XamlExplorerHostIslandWindow",
                   "MultitaskingViewFrame", "ForegroundStaging", "Windows.UI.Core.CoreWindow.Search"})
NAMES = {"msedge": "Edge", "winword": "Word", "excel": "Excel", "powerpnt": "PowerPoint", "outlook": "Outlook",
         "olk": "Outlook", "code": "VS Code", "windowsterminal": "Terminal", "explorer": "File Explorer",
         "acrord32": "Acrobat", "acrobat": "Acrobat", "ms-teams": "Teams", "onenote": "OneNote"}

log = logging.getLogger(__name__)
TEXT_PATTERN, VALUE_PATTERN = 10014, 10002
PROP_PASSWORD, PROP_TYPE = 30019, 30003
DOCUMENT, EDIT = 50030, 50004
VT_I4, VT_BOOL = 3, 11
BUTTON, MENU_ITEM = 50000, 50011
CHILDREN, SUBTREE = 2, 7
IS_PASSWORD = 35
_TEXT_IID = guid("{32eba289-3583-42c9-9c59-3b6d9a1e9b6a}")
_VALUE_IID = guid("{a94cd8b1-0844-4cd6-9d2d-640537ab39e9}")
PASSWORD = "There's a password field here, so nothing was read."

user32 = ctypes.WinDLL("user32")
kernel32 = ctypes.WinDLL("kernel32")
user32.GetForegroundWindow.restype = w.HWND
user32.FindWindowExW.restype = w.HWND
user32.FindWindowExW.argtypes = [w.HWND, w.HWND, w.LPCWSTR, w.LPCWSTR]
kernel32.OpenProcess.restype = w.HANDLE
kernel32.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
kernel32.CloseHandle.argtypes = [w.HANDLE]
kernel32.QueryFullProcessImageNameW.argtypes = [w.HANDLE, w.DWORD, w.LPWSTR, ctypes.POINTER(w.DWORD)]


class Variant(ctypes.Structure):
    _fields_ = [("vt", ctypes.c_ushort), ("pad", ctypes.c_ushort * 3), ("value", ctypes.c_longlong),
                ("more", ctypes.c_longlong)]


def title_of(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(600)
    user32.GetWindowTextW(w.HWND(hwnd), buf, 600)
    return buf.value


def class_of(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(w.HWND(hwnd), buf, 256)
    return buf.value


def _exe(hwnd: int) -> str:
    pid = w.DWORD()
    user32.GetWindowThreadProcessId(w.HWND(hwnd), ctypes.byref(pid))
    handle = kernel32.OpenProcess(0x1000, False, pid.value)  # only its name: PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return ""
    try:
        buf, size = ctypes.create_unicode_buffer(1024), w.DWORD(1024)
        return buf.value if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)) else ""
    finally:
        kernel32.CloseHandle(handle)


def app_of(hwnd: int) -> str:
    """The app's short name ("chrome"). A Store app lives inside Windows' own frame: name the app, not the frame."""
    key = rules.app_key(_exe(hwnd))
    if key == "applicationframehost":
        inner = user32.FindWindowExW(hwnd, None, "Windows.UI.Core.CoreWindow", None)
        return rules.app_key(_exe(inner)) if inner else ""
    return key


def shown_name(app: str) -> str:
    return NAMES.get(app, app[:1].upper() + app[1:])


class Reader:
    """UI Automation for one look, on its own thread. ``focused`` is set as soon as the focused part is known, so the
    small window can take the focus without changing what gets read."""

    def __init__(self) -> None:
        self.uia = create("{ff48dba4-60ef-4201-aa87-54103eef594e}", "{30cbe57d-d9d0-452a-ab13-7ac5ac4825ee}")
        self.end = time.monotonic() + BUDGET_S

    def in_time(self) -> None:
        if time.monotonic() > self.end:
            raise ComError("too slow")

    def condition(self, prop: int, kind: int, value: int) -> Com:
        return self.uia.get(23, prop, Variant(kind, (0, 0, 0), value), types=(ctypes.c_int, Variant))

    def find_all(self, root: Com, prop: int, kind: int, value: int) -> list[Com]:
        found = root.get(6, SUBTREE, self.condition(prop, kind, value), types=(ctypes.c_int, P))
        return [found.get(4, i, types=(ctypes.c_int,)) for i in range(found.number(3))] if found else []

    def has_password(self, root: Com) -> bool:
        return any(el.number(IS_PASSWORD) for el in self.find_all(root, PROP_PASSWORD, VT_BOOL, 0xFFFF))

    @staticmethod
    def text_pattern(el: Com) -> Com:
        try:
            return el.get(14, TEXT_PATTERN, _TEXT_IID, types=(ctypes.c_int, P))
        except ComError:
            return Com(None)

    @staticmethod
    def value(el: Com) -> str:
        try:
            pattern = el.get(14, VALUE_PATTERN, _VALUE_IID, types=(ctypes.c_int, P))
            return pattern.text(4)[:MAX_CHARS] if pattern else ""
        except ComError:
            return ""

    def selection(self, el: Com) -> str:
        """The selected text around the focused part. Empty when there's none, or any of it is a password field."""
        walker = self.uia.get(16)
        for _ in range(8):
            if not el:
                return ""
            self.in_time()
            pattern = self.text_pattern(el)
            if pattern:
                got = []
                ranges = pattern.get(5)
                for i in range(min(ranges.number(3), 20) if ranges else 0):
                    piece = ranges.get(4, i, types=(ctypes.c_int,))
                    if self._touches_password(piece):
                        raise PasswordHere
                    got.append(piece.text(12, MAX_CHARS, types=(ctypes.c_int,)))
                text = "\n".join(t for t in got if t.strip())
                if text:
                    return text
            el = walker.get(3, el, types=(P,))
        return ""

    @staticmethod
    def _touches_password(piece: Com) -> bool:
        around = piece.get(11)
        if around and around.number(IS_PASSWORD):
            return True
        inside = piece.get(20)
        return any(inside.get(4, i, types=(ctypes.c_int,)).number(IS_PASSWORD)
                   for i in range(min(inside.number(3), 200) if inside else 0))

    def window_text(self, root: Com, title: str, kinds: tuple[int, ...]) -> str:
        """The words of the document the window is named after, else the longest one. Not the menus around it."""
        best = ""
        for kind in kinds:
            for el in self.find_all(root, PROP_TYPE, VT_I4, kind)[:12]:
                self.in_time()
                if el.number(IS_PASSWORD):
                    raise PasswordHere
                pattern = self.text_pattern(el)
                text = ""
                if pattern:
                    text = pattern.get(7).text(12, MAX_CHARS, types=(ctypes.c_int,))
                    name = el.text(23).strip()
                    if text.strip() and len(name) > 2 and title.startswith(name):
                        return text
                elif kind == EDIT:  # an older app's plain text box has a value and nothing else
                    text = self.value(el)
                if len(text.strip()) > len(best.strip()):
                    best = text
            if best.strip():
                return best
        return best


class PasswordHere(Exception):
    pass


def tidy(text: str) -> str:
    lines = [" ".join(line.replace("\ufffc", " ").split()) for line in str(text).replace("\r", "\n").split("\n")]
    out: list[str] = []
    for line in lines:
        if line or (out and out[-1]):
            out.append(line)
    return rules.scrub("\n".join(out).strip()[:MAX_CHARS])


def nothing(app: str, why: str) -> dict[str, Any]:
    return {"kind": "none", "app": shown_name(app), "exe": app, "title": "", "text": "", "why": why}


def allowed(hwnd: int, blocked: Any = (), once: bool = False) -> dict[str, Any] | None:
    """The quick rules, before anything is read: None means go ahead; otherwise why nothing is read."""
    if not hwnd or class_of(hwnd) in SHELL:
        return nothing("", "")
    app = app_of(hwnd)
    if why := rules.why_not(app, blocked, once):
        return nothing(app, why)
    if rules.is_browser(app) and rules.private_title(title_of(hwnd)):
        return nothing(app, "Private browser windows are never read.")
    return None


def private_toolbar(reader: Reader, root: Com) -> bool:
    """A browser also marks a private window beside its address bar, and Chrome does so only there, not in the title.
    Walks the browser's own frame and never the page, so no page can hide the badge or fake it."""
    everything, queue, buttons = reader.uia.get(21), [root], 0
    while queue:
        inside = queue.pop(0).get(6, CHILDREN, everything, types=(ctypes.c_int, P))
        for i in range(inside.number(3) if inside else 0):
            reader.in_time()
            el = inside.get(4, i, types=(ctypes.c_int,))
            kind = el.number(21)
            if kind == DOCUMENT:
                continue
            if kind in (BUTTON, MENU_ITEM):
                buttons += 1
                if rules.PRIVATE_BUTTON.match(el.text(23).strip()):
                    return True
            queue.append(el)
    if not buttons:  # its frame can't be seen, so nobody can say this isn't a private window
        raise ComError("no browser frame")
    return False


def read(hwnd: int, focused: threading.Event) -> dict[str, Any]:
    """The look itself. Call on its own thread, after ``allowed`` said yes."""
    ctypes.WinDLL("ole32").CoInitializeEx(None, 0)
    app, title = app_of(hwnd), title_of(hwnd)
    try:
        reader = Reader()
        try:
            focus = reader.uia.get(8)
        except ComError:
            focus = Com(None)
        if user32.GetForegroundWindow() != hwnd:  # something else came to the front: its focus isn't ours to read
            focus = Com(None)
        focused.set()
        if focus and focus.number(IS_PASSWORD):
            raise PasswordHere
        root = reader.uia.get(6, hwnd, types=(w.HWND,))
        if rules.is_browser(app) and private_toolbar(reader, root):
            return nothing(app, "Private browser windows are never read.")
        out = {"kind": "selection", "app": shown_name(app), "exe": app, "title": title[:200], "why": ""}
        text = tidy(reader.selection(focus)) if focus else ""
        if text:
            return {**out, "text": text}
        browser = rules.is_browser(app)
        kinds = (DOCUMENT,) if browser else (DOCUMENT, EDIT)  # a browser's own text box is its address bar
        text = tidy(reader.window_text(root, title, kinds))
        for _ in range(3 if browser else 0):
            if text:
                break
            time.sleep(WAKE_S)
            text = tidy(reader.window_text(root, title, kinds))
        reader.in_time()
        if reader.has_password(root):  # asked last: by now the whole page is there to look through
            raise PasswordHere
        return {**out, "kind": "window", "text": text,
                "why": "" if text else "This window doesn't share its text. Select some and press the hotkey again."}
    except PasswordHere:
        return nothing(app, PASSWORD)
    except (ComError, OSError, ValueError):
        log.debug("this window could not be read", exc_info=True)
        return nothing(app, "Couldn't read this window, so nothing was read.")
    finally:
        focused.set()


def start(hwnd: int, done: Callable[[dict[str, Any]], None]) -> threading.Event:
    """Read in the background; ``done`` gets the result once (on that thread). Returns the "focus is known" event."""
    focused, once = threading.Event(), threading.Lock()

    def finish(result: dict[str, Any]) -> None:
        if once.acquire(blocking=False):
            timer.cancel()
            done(result)

    timer = threading.Timer(BUDGET_S + 0.5, lambda: finish(
        nothing(app_of(hwnd), "This window took too long to answer, so nothing was read.")))
    timer.daemon = True
    timer.start()
    threading.Thread(target=lambda: finish(read(hwnd, focused)), daemon=True).start()
    return focused
