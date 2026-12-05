"""Optional private additions: tables that name features left out of the public export.

``extra(key, default)`` returns the entry for ``key`` from the optional ``_private`` module, or ``default``
when that module isn't there (it isn't in the public export).
"""
from __future__ import annotations

from typing import Any


def extra(key: str, default: Any) -> Any:
    try:
        from . import _private
    except ImportError:
        return default
    return _private.EXTRA.get(key, default)
