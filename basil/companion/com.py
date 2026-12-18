"""The little bit of COM this needs, on ctypes alone: call a method by its place in the interface, make a callback
object, and nothing else. Windows only."""
from __future__ import annotations

import ctypes
import uuid
from collections.abc import Callable
from ctypes import wintypes as w
from typing import Any

HRESULT = ctypes.c_long
P = ctypes.c_void_p
ole32 = ctypes.WinDLL("ole32")
oleaut32 = ctypes.WinDLL("oleaut32")
ole32.CoCreateInstance.argtypes = [P, P, w.DWORD, P, P]
ole32.CoTaskMemFree.argtypes = [P]
oleaut32.SysFreeString.argtypes = [P]
oleaut32.SysStringLen.argtypes = [P]


def guid(text: str) -> Any:
    return (ctypes.c_byte * 16).from_buffer_copy(uuid.UUID(text).bytes_le)


class ComError(OSError):
    pass


class Com:
    """One interface pointer. Released when Python lets go of it."""

    def __init__(self, pointer: int | None) -> None:
        self.ptr = pointer or 0

    def __bool__(self) -> bool:
        return bool(self.ptr)

    def call(self, slot: int, *args: Any, types: tuple[Any, ...] = ()) -> int:
        """Call method number `slot`. Raises ComError when it fails. Pass a Com itself, never its bare pointer: the
        argument then keeps the object alive until the call is over."""
        if not self.ptr:
            raise ComError("nothing there")
        table = ctypes.cast(self.ptr, ctypes.POINTER(ctypes.POINTER(P))).contents
        hr = int(ctypes.WINFUNCTYPE(HRESULT, P, *types)(table[slot])(
            self.ptr, *(a.ptr if isinstance(a, Com) else a for a in args)))
        if hr < 0:
            raise ComError(f"0x{hr & 0xFFFFFFFF:08X}")
        return hr

    def get(self, slot: int, *args: Any, types: tuple[Any, ...] = ()) -> Com:
        """A method whose last argument hands back another interface."""
        out = P()
        self.call(slot, *args, ctypes.byref(out), types=(*types, P))
        return Com(out.value)

    def number(self, slot: int) -> int:
        out = ctypes.c_int(0)
        self.call(slot, ctypes.byref(out), types=(P,))
        return out.value

    def text(self, slot: int, *args: Any, types: tuple[Any, ...] = (), bstr: bool = True) -> str:
        out = P()
        self.call(slot, *args, ctypes.byref(out), types=(*types, P))
        if not out.value:
            return ""
        try:
            if bstr:
                return ctypes.wstring_at(out.value, oleaut32.SysStringLen(out))
            return ctypes.wstring_at(out.value)
        finally:
            oleaut32.SysFreeString(out) if bstr else ole32.CoTaskMemFree(out)

    def query(self, iid: str) -> Com:
        return self.get(0, guid(iid), types=(P,))

    def __del__(self) -> None:
        if self.ptr:
            ptr, self.ptr = self.ptr, 0
            try:
                table = ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(P))).contents
                ctypes.WINFUNCTYPE(ctypes.c_ulong, P)(table[2])(ptr)
            except Exception:  # noqa: BLE001 - Python is shutting down
                pass


def create(clsid: str, iid: str) -> Com:
    out = P()
    hr = ctypes.c_long(ole32.CoCreateInstance(guid(clsid), None, 1, guid(iid), ctypes.byref(out))).value
    if hr < 0:
        raise ComError(f"0x{hr & 0xFFFFFFFF:08X}")
    return Com(out.value)


_alive: list[Any] = []  # a callback object lives as long as the program: Windows holds bare pointers to it


def callback(invoke: Callable[[int, int], None], first: Any = P) -> Any:
    """A COM object with one method, Invoke(first, second), as every WebView2 event and completion handler has."""
    def on_invoke(_this: int, a: Any, b: int) -> int:
        try:
            invoke(a, b)
        except Exception:  # noqa: BLE001 - never let a Python error cross into Windows
            import logging

            logging.getLogger(__name__).exception("a window event failed")
        return 0

    def on_query(this: int, _iid: int, out: int) -> int:
        ctypes.cast(out, ctypes.POINTER(P))[0] = this
        return 0

    protos = (ctypes.WINFUNCTYPE(HRESULT, P, P, P)(on_query), ctypes.WINFUNCTYPE(ctypes.c_ulong, P)(lambda _t: 2),
              ctypes.WINFUNCTYPE(ctypes.c_ulong, P)(lambda _t: 1), ctypes.WINFUNCTYPE(HRESULT, P, first, P)(on_invoke))
    table = (P * 4)(*(ctypes.cast(f, P).value for f in protos))
    thing = P(ctypes.addressof(table))
    _alive.append((protos, table, thing))
    return ctypes.byref(thing)


def borrowed(pointer: int) -> Com:
    """An interface an event handed us: take our own hold on it."""
    table = ctypes.cast(pointer, ctypes.POINTER(ctypes.POINTER(P))).contents
    ctypes.WINFUNCTYPE(ctypes.c_ulong, P)(table[1])(pointer)
    return Com(pointer)
