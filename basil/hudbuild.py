"""The current HUD build id, so a wall tablet left on for weeks can tell it's running an old HUD.

The id is the entry script's file name in ``hud/dist/index.html`` (Vite puts a content hash in it, e.g.
``index-Byaeu8tJ.js``), which the running HUD can read from its own ``<script>`` tag without asking. Cached by
the file's modification time, so a rebuild shows up on the next request.
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

_ENTRY = re.compile(r'<script[^>]+type="module"[^>]+src="/assets/(index-[^"/]+\.js)"')
_cache: dict[str, tuple[float, str]] = {}


def build_id(dist: Path) -> str:
    """'index-Byaeu8tJ.js' for the built HUD, a short hash of index.html if the entry isn't found, '' if unbuilt."""
    page = Path(dist) / "index.html"
    try:
        mtime = page.stat().st_mtime
    except OSError:
        return ""
    key = str(page)
    hit = _cache.get(key)
    if hit and hit[0] == mtime:
        return hit[1]
    html = page.read_text(encoding="utf-8", errors="replace")
    m = _ENTRY.search(html)
    out = m.group(1) if m else "sha-" + hashlib.sha1(html.encode("utf-8")).hexdigest()[:12]
    _cache[key] = (mtime, out)
    return out
