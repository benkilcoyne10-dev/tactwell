"""Reading a dropped file in its own process, so a broken or hostile file never hangs or crashes the app.

``run_limited(data, target)`` runs ``python -m basil.cos.docsin_read <module:function>`` with the file on standard
input and the result as JSON on standard output, and stops it after TIME_LIMIT_S. A plain child process, not
multiprocessing, so nothing of the app starts again in it (on Windows multiprocessing re-runs the starting script).
Only this module's readers (and the tests' stand-ins) are ever run in it.
"""
from __future__ import annotations

import importlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

TIME_LIMIT_S = 20.0
MAX_PAGES = 100
MAX_TEXT = 200_000
ROOT = Path(__file__).resolve().parents[2]  # the folder that holds the basil package
ALLOWED = ("basil.cos.docsin_read:", "tests.")
NO_READER = ("needs a text reader that isn't installed, so nothing was pulled from it. Fill it in by hand, or drop "
             "a PDF that has real text in it.")


def _on_disk(data: bytes, kind: str, read: Any) -> Any:
    """The vault's readers take a file on disk; this copy is gone again before the answer goes back."""
    folder = tempfile.mkdtemp(prefix="docsin-")
    path = Path(folder) / ("file" + kind)
    try:
        path.write_bytes(data)
        return read(path)
    finally:
        try:
            path.unlink(missing_ok=True)
            os.rmdir(folder)
        except OSError:
            pass


def pdf(data: bytes) -> dict[str, str]:
    from ..tools.documents import pdf_pages

    pages = _on_disk(data, ".pdf", pdf_pages)
    if pages is None:
        return {"text": "", "note": "That PDF is locked, damaged or too long, so nothing was pulled from it."}
    if len(pages) > MAX_PAGES:
        return {"text": "", "note": f"That PDF has {len(pages)} pages; files up to {MAX_PAGES} pages are read."}
    text = "\n".join(pages).strip()[:MAX_TEXT]
    if len(re.findall(r"[A-Za-z]", text)) < 20:
        return {"text": "", "note": f"This PDF is a scan: its pages are pictures. Reading them {NO_READER}"}
    return {"text": text, "note": ""}


def _words(data: bytes, kind: str) -> dict[str, str]:
    from ..tools.documents import read_text

    text = (_on_disk(data, kind, read_text) or "").strip()[:MAX_TEXT]
    return {"text": text, "note": ""} if text else {"text": "", "note": "There were no words in that file to read."}


def txt(data: bytes) -> dict[str, str]:
    return _words(data, ".txt")


def docx(data: bytes) -> dict[str, str]:
    return _words(data, ".docx")


def child_env() -> dict[str, str]:
    """What the reader of a stranger's file gets: what Python and the system need, never a key, a token or the PIN."""
    from ..claude_runner import SECRETISH, clean_env

    python = {k: v for k, v in os.environ.items() if not SECRETISH.search(k) and "PIN" not in k.upper() and (
        k.upper().startswith(("PYTHON", "LC_")) or k.upper() in ("VIRTUAL_ENV", "TMPDIR", "SSL_CERT_FILE"))}
    return {**clean_env(), **python}


def run_limited(data: bytes, target: str, timeout_s: float = TIME_LIMIT_S) -> dict[str, str]:
    """``target(data)`` in its own process, stopped after ``timeout_s``: {"text", "note"}, never raises."""
    cmd = [sys.executable, "-m", "basil.cos.docsin_read", target]
    env = {**child_env(), "PYTHONDONTWRITEBYTECODE": "1", "PYTHONIOENCODING": "utf-8"}
    try:
        done = subprocess.run(cmd, input=data, capture_output=True, timeout=timeout_s, cwd=str(ROOT), env=env,
                              check=False, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired:  # subprocess.run has already stopped it
        return {"text": "", "note": f"Reading the file took more than {timeout_s:.0f} seconds, so it was stopped."}
    except OSError as exc:
        return {"text": "", "note": f"The file reader couldn't start ({type(exc).__name__})."}
    try:
        result = json.loads(done.stdout.decode("utf-8", errors="replace")) if done.returncode == 0 else None
    except ValueError:
        result = None
    if not isinstance(result, dict):
        return {"text": "", "note": "Reading the file crashed its reader, so it was skipped."}
    return {"text": str(result.get("text") or "")[:MAX_TEXT], "note": str(result.get("note") or "")}


def main(argv: list[str]) -> int:
    if len(argv) != 2 or ":" not in argv[1] or not argv[1].startswith(ALLOWED):
        return 2
    module, func = argv[1].split(":", 1)
    data = sys.stdin.buffer.read()
    try:
        result = getattr(importlib.import_module(module), func)(data)
    except BaseException as exc:  # noqa: BLE001 - anything, even a MemoryError, is reported, not raised
        result = {"text": "", "note": f"That file is damaged, so nothing was pulled from it ({type(exc).__name__})."}
    sys.stdout.write(json.dumps(result))
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
