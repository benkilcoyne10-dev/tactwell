"""Write a file all at once: a crash or a full disk leaves the old one, never half of the new one."""
from __future__ import annotations

import errno
import os
import sqlite3
import stat
from collections.abc import Callable
from pathlib import Path
from typing import IO, Any


def disk_full(exc: BaseException | None) -> bool:
    """A full disk, as SQLite or the file system reports it, anywhere in the chain of causes."""
    seen = 0
    while exc is not None and seen < 10:
        if isinstance(exc, OSError) and exc.errno == errno.ENOSPC:
            return True
        if isinstance(exc, sqlite3.Error) and ("disk is full" in str(exc) or
                                               getattr(exc, "sqlite_errorcode", None) == 13):  # SQLITE_FULL
            return True
        exc, seen = exc.__cause__ or exc.__context__, seen + 1
    return False


def _replace(path: Path, write: Callable[[IO[Any]], Any], mode: str, **kw: Any) -> None:
    # A link (the Mac install's app/.env points at settings.env) is written through, not swapped for a plain file
    # the next update deletes. The new file gets the old one's permissions, so a private .env stays private.
    path = Path(os.path.realpath(path))
    draft = path.with_name(f".{path.name}.part")
    try:
        keep = stat.S_IMODE(os.stat(path).st_mode)
    except OSError:
        keep = None
    try:
        draft.unlink(missing_ok=True)
        fd = os.open(draft, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0),
                     0o666 if keep is None else keep)
        with open(fd, mode, **kw) as fh:
            write(fh)
        if keep is not None:
            os.chmod(draft, keep)
        os.replace(draft, path)
    finally:
        draft.unlink(missing_ok=True)


def write_text(path: Path, text: str, newline: str | None = None) -> None:
    _replace(Path(path), lambda fh: fh.write(text), "w", encoding="utf-8", newline=newline)


def write_bytes(path: Path, data: bytes) -> None:
    _replace(Path(path), lambda fh: fh.write(data), "wb")
