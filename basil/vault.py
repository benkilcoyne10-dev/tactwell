"""Secrets at rest (BACKLOG 24): sign-in tokens sealed with Windows DPAPI, for this Windows user on this PC only.

A copied database, a backup or a stray copy of data/ leaks nothing: the sealed text only opens for the same user
on the same PC (Windows keeps the key, tied to his login). What's sealed:

* Spotify's sign-in tokens (the settings table, so also in every nightly backup of the database);
* Google's token file (data/google_token.json: the Gmail and Calendar sign-in).

Plain values written before this keep working and are sealed the first time they're read. On another PC (Basil
moved to the Framework box) or another Windows user a sealed value won't open: that reads as signed out, and the user
signs in once more there. The Home Assistant token stays in .env (the user's rule: Basil never edits .env), which
backups never include. Through crypt32.dll by ctypes: nothing to install, and nothing unsigned loads.
"""
from __future__ import annotations

import base64
import sys
from typing import Any

PREFIX = "dpapi:v1:"
_ENTROPY = b"basil-secrets-at-rest-v1"  # keeps Basil's sealed values apart from anything else this user seals


class VaultError(Exception):
    """A sealed value that won't open here (another PC, another Windows user, or damaged)."""


def available() -> bool:
    return sys.platform == "win32"


def _api() -> tuple[Any, Any, Any]:
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    for fn in (crypt32.CryptProtectData, crypt32.CryptUnprotectData):
        fn.restype = wintypes.BOOL
    crypt32.CryptProtectData.argtypes = [ctypes.POINTER(Blob), wintypes.LPCWSTR, ctypes.POINTER(Blob), ctypes.c_void_p,
                                         ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
    crypt32.CryptUnprotectData.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.POINTER(Blob), ctypes.c_void_p,
                                           ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p
    return Blob, crypt32, kernel32


def _run(data: bytes, seal: bool) -> bytes:
    import ctypes

    Blob, crypt32, kernel32 = _api()
    src, ent = ctypes.create_string_buffer(data, len(data)), ctypes.create_string_buffer(_ENTROPY, len(_ENTROPY))
    blob_in = Blob(len(data), ctypes.cast(src, ctypes.POINTER(ctypes.c_char)))
    blob_ent = Blob(len(_ENTROPY), ctypes.cast(ent, ctypes.POINTER(ctypes.c_char)))
    out = Blob()
    ui_forbidden = 0x1  # never a prompt: Basil runs unattended
    ok = (crypt32.CryptProtectData(ctypes.byref(blob_in), "Basil", ctypes.byref(blob_ent), None, None, ui_forbidden,
                                   ctypes.byref(out)) if seal else
          crypt32.CryptUnprotectData(ctypes.byref(blob_in), None, ctypes.byref(blob_ent), None, None, ui_forbidden,
                                     ctypes.byref(out)))
    if not ok:
        raise VaultError(f"DPAPI {'seal' if seal else 'open'} failed (Windows error {ctypes.get_last_error()})")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        kernel32.LocalFree(ctypes.cast(out.pbData, ctypes.c_void_p))


def is_sealed(value: str | None) -> bool:
    return bool(value) and str(value).startswith(PREFIX)


def seal(text: str) -> str:
    """The text sealed for this Windows user on this PC ("" stays ""; off Windows it stays as it is)."""
    if not text or not available():
        return text
    return PREFIX + base64.b64encode(_run(text.encode("utf-8"), True)).decode("ascii")


def unseal(value: str | None) -> str:
    """The plain text back. A value that was never sealed comes back as it is (written before Basil sealed)."""
    if not is_sealed(value):
        return value or ""
    if not available():
        raise VaultError("a sealed secret only opens on the Windows PC that sealed it")
    try:
        raw = base64.b64decode(str(value)[len(PREFIX):], validate=True)
    except ValueError as exc:
        raise VaultError("the sealed secret is damaged") from exc
    return _run(raw, False).decode("utf-8")
