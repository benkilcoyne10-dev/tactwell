"""Dated records: every sheet and filed form photographed into one folder, named by date.

The user snaps a sheet or a stamped form from his phone; Basil saves it under data/records/filed as
"2026-12-05_sheet-s1733_1.jpg" or "2027-01-04_form-declaration_1.pdf", so if a filing is ever questioned
there's a dated copy of each page. Only images and PDFs are accepted (checked by their first bytes,
not the name), 15 MB at most, and file names are built by Basil, never taken from the upload.
"""
from __future__ import annotations

from ._extra import extra

import re
from pathlib import Path
from typing import Any

MAX_BYTES = 15 * 1024 * 1024
KINDS = ("sheet", "form")
_REF = re.compile(r"[^a-z0-9-]")
_NAME = re.compile(r"^(\d{4}-\d{2}-\d{2})_(sheet|form)-([a-z0-9-]{1,40})_(\d{1,3})\.(jpg|png|webp|heic|pdf)$")
CONTENT_TYPES = {"jpg": "image/jpeg", "png": "image/png", "webp": "image/webp", "heic": "image/heic",
                 "pdf": "application/pdf"}


def sniff(data: bytes) -> str | None:
    """The file type from its first bytes: jpg, png, webp, heic or pdf; None for anything else."""
    if data[:3] == b"\xff\xd8\xff":
        return "jpg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    if data[4:8] == b"ftyp" and data[8:12] in (b"heic", b"heix", b"mif1", b"msf1", b"hevc"):
        return "heic"
    if data[:5] == b"%PDF-":
        return "pdf"
    return None


class Records:
    def __init__(self, data_dir: str | Path, clock: Any) -> None:
        self.folder = Path(data_dir) / "records" / extra("records.folder", "filed")
        self.clock = clock

    def save(self, kind: str, ref: str, data: bytes, day: str = "") -> dict[str, Any]:
        if kind not in KINDS:
            raise ValueError(f"kind must be one of {', '.join(KINDS)}")
        ref = _REF.sub("", str(ref or "").lower())[:40]
        if not ref:
            raise ValueError("say which sheet or form this is")
        if not data:
            raise ValueError("send the photo")
        if len(data) > MAX_BYTES:
            raise ValueError("that file is over 15 MB")
        ext = sniff(data)
        if ext is None:
            raise ValueError("only photos (JPEG, PNG, WebP, HEIC) or PDFs")
        day = day or self.clock.now().date().isoformat()
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
            raise ValueError("day must look like 2026-12-05")
        self.folder.mkdir(parents=True, exist_ok=True)
        taken = [_NAME.match(p.name) for p in self.folder.glob(f"{day}_{kind}-{ref}_*")]
        n = 1 + max((int(m.group(4)) for m in taken if m), default=0)  # past a gap, never onto a later page
        name = f"{day}_{kind}-{ref}_{n}.{ext}"
        with (self.folder / name).open("xb") as f:
            f.write(data)
        return self._entry(name)

    @staticmethod
    def _entry(name: str) -> dict[str, Any]:
        m = _NAME.match(name)
        assert m is not None
        return {"name": name, "date": m.group(1), "kind": m.group(2), "ref": m.group(3), "n": int(m.group(4)),
                "type": CONTENT_TYPES[m.group(5)]}

    def list(self) -> list[dict[str, Any]]:
        if not self.folder.is_dir():
            return []
        return [self._entry(p.name) for p in sorted(self.folder.iterdir()) if _NAME.match(p.name)]

    def path(self, name: str) -> Path | None:
        """A saved record by its exact name; anything else (paths, other files) is None."""
        if not _NAME.match(str(name or "")):
            return None
        p = self.folder / name
        return p if p.is_file() else None

    def summary(self) -> dict[str, Any]:
        items = self.list()
        return {"count": len(items), "sheets": sorted({i["ref"] for i in items if i["kind"] == "sheet"}),
                "forms": sorted({i["ref"] for i in items if i["kind"] == "form"}), "folder": str(self.folder)}
