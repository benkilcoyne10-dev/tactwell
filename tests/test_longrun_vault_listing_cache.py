"""Long run: the Documents screen lists every vault file with its scanned pages. Past 64 PDFs (the page cache's size)
every visit parsed every PDF again, and the page went from about 10 ms to about 100 ms. An unchanged PDF is parsed
once; a changed file, a new one and a scanned page Claude has read since still show."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest

pypdf = pytest.importorskip("pypdf")

from basil.tools import documents  # noqa: E402
from basil.tools.files import Workspace  # noqa: E402


def _pdf(text: str) -> bytes:
    body = "BT /F1 10 Tf 40 760 Td " + (f"({text}) Tj " if text else "") + "ET"
    objects = ["<< /Type /Catalog /Pages 2 0 R >>", "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
               "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
               "/Resources << /Font << /F1 5 0 R >> >> >>",
               f"<< /Length {len(body)} >>\nstream\n{body}\nendstream",
               "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for i, obj in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n{obj}\nendobj\n".encode("latin-1")
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{off:010d} 00000 n \n".encode() for off in offsets)
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


def _row(listing: dict[str, Any], name: str) -> dict[str, Any]:
    return next(d for d in listing["documents"] if d["file"] == name)


def test_unchanged_pdfs_are_parsed_once(tmp_path: Path, db: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    ws = Workspace(tmp_path / "ws")
    folder = ws.path(documents.FOLDER)
    folder.mkdir(parents=True)
    for i in range(80):
        (folder / f"placeholder-{i:02d}.pdf").write_bytes(_pdf(f"Placeholder manual {i}"))
    scan = folder / "placeholder-scan.pdf"
    scan.write_bytes(_pdf(""))
    (folder / "placeholder-note.txt").write_text("Placeholder note\n", encoding="utf-8")
    documents._pdf_pages.cache_clear()
    parsed: list[str] = []
    real = pypdf.PdfReader

    def counting(path: Any, *args: Any, **kwargs: Any) -> Any:
        parsed.append(Path(path).name)
        return real(path, *args, **kwargs)

    monkeypatch.setattr(pypdf, "PdfReader", counting)

    first = documents.listing(ws, db)
    assert len(parsed) == 81 and len(first["documents"]) == 82
    assert _row(first, "placeholder-03.pdf")["searchable"] is True
    assert _row(first, "placeholder-scan.pdf") == {"file": "placeholder-scan.pdf", "searchable": False, "to_read": 1,
                                                   "est_usd": documents._price(1), "next_pages": 1,
                                                   "next_usd": documents._price(1), "claude_read": 0, "unreadable": 0}
    parsed.clear()
    assert documents.listing(ws, db) == first
    assert parsed == []  # nothing changed: nothing parsed again

    db.set_setting(documents._key(scan), json.dumps({"pages": {"0": "Placeholder receipt"}}))  # Claude read the scan
    changed = folder / "placeholder-07.pdf"
    changed.write_bytes(_pdf("Placeholder manual seven, second edition"))
    os.utime(changed, ns=(1, 1_800_000_000_000_000_000))
    (folder / "placeholder-new.pdf").write_bytes(_pdf("Placeholder new manual"))
    (folder / "placeholder-05.pdf").unlink()
    parsed.clear()
    third = documents.listing(ws, db)
    assert sorted(parsed) == ["placeholder-07.pdf", "placeholder-new.pdf"]
    assert {d["file"] for d in third["documents"]} == {d["file"] for d in first["documents"]} - {
        "placeholder-05.pdf"} | {"placeholder-new.pdf"}
    assert _row(third, "placeholder-scan.pdf")["searchable"] is True
    assert (_row(third, "placeholder-scan.pdf")["to_read"], _row(third, "placeholder-scan.pdf")["claude_read"]) == (0, 1)
    assert _row(third, "placeholder-new.pdf")["searchable"] is True
