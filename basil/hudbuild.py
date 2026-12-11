"""The current HUD build id, so a wall tablet left on for weeks can tell it's running an old HUD.

The id is the entry script's file name in ``hud/dist/index.html`` (Vite puts a content hash in it, e.g.
``index-Byaeu8tJ.js``), which the running HUD can read from its own ``<script>`` tag without asking. Cached by
every request: the release zip stamps every file 1980-01-01, so a modification time can't tell an update apart
(and index.html is small).
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

_ENTRY = re.compile(r'<script[^>]+type="module"[^>]+src="/assets/(index-[^"/]+\.js)"')


def build_id(dist: Path) -> str:
    """'index-Byaeu8tJ.js' for the built HUD, a short hash of index.html if the entry isn't found, '' if unbuilt."""
    page = Path(dist) / "index.html"
    try:
        html = page.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    m = _ENTRY.search(html)
    return m.group(1) if m else "sha-" + hashlib.sha1(html.encode("utf-8")).hexdigest()[:12]
