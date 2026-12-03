"""Write a file all at once: a crash or a full disk leaves the old one, never half of the new one."""
from __future__ import annotations

import os
from pathlib import Path


def write_text(path: Path, text: str, newline: str | None = None) -> None:
    draft = path.with_name(f".{path.name}.part")
    try:
        draft.write_text(text, encoding="utf-8", newline=newline)
        os.replace(draft, path)
    finally:
        draft.unlink(missing_ok=True)
