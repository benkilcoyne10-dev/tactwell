"""Names that belong to one person's town and state. The code ships placeholders; ``data/local_places.yaml``
(git-ignored) maps each placeholder back to the real name, so a string wrapped in ``L()`` reads as before."""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

import yaml


def load(path: str | Path | None = None) -> dict[str, Any]:
    file = Path(path or os.environ.get("BASIL_LOCAL_PLACES") or
                Path(__file__).resolve().parent.parent / "data" / "local_places.yaml")
    if not file.is_file():
        return {}
    data = yaml.safe_load(file.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):  # a broken file says so at start rather than silently dropping the names
        raise ValueError(f"{file} must be a YAML mapping")
    return data


PACK = load()


def own(key: str, default: Any) -> Any:
    """The owner's own value for ``key`` (the private build), else ``default`` (the public build's)."""
    return PACK.get(key, default)


def L(text: str, pack: dict[str, Any] | None = None) -> str:
    names: dict[str, str] = (PACK if pack is None else pack).get("names") or {}
    if not names:
        return text
    # whole names only (FR never rewrites FROM); a regex's \b written before a name still counts as an edge
    parts = [(r"(?:(?<![A-Za-z])|(?<=\\b))" if k[0].isalpha() else "") + re.escape(k) +
             (r"(?![A-Za-z])" if k[-1].isalpha() else "") for k in sorted(names, key=len, reverse=True)]
    return re.sub("|".join(parts), lambda m: str(names[m.group(0)]), text)
