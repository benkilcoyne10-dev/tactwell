"""Dated records: sheet and form photos saved by date, type checked by content, names built by Basil."""
from __future__ import annotations

from datetime import datetime

import pytest

from basil.clock import Clock
from basil.cos.records import Records, sniff
from tests.conftest import CHICAGO

JPEG = b"\xff\xd8\xff\xe0" + b"0" * 64
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64
PDF = b"%PDF-1.7\n" + b"0" * 64
HEIC = b"\x00\x00\x00\x18ftypheic" + b"0" * 64


@pytest.mark.parametrize("data,ext", [(JPEG, "jpg"), (PNG, "png"), (PDF, "pdf"), (HEIC, "heic"),
                                      (b"RIFF\x00\x00\x00\x00WEBPVP8 ", "webp"), (b"MZ\x90\x00exe", None),
                                      (b"<script>", None)])
def test_sniff(data, ext) -> None:  # type: ignore[no-untyped-def]
    assert sniff(data) == ext


def make(tmp_path) -> Records:  # type: ignore[no-untyped-def]
    clock = Clock("America/Chicago")
    clock.freeze(datetime(2026, 12, 5, 14, 0, tzinfo=CHICAGO))
    return Records(tmp_path, clock)


def test_saves_by_date_and_counts(tmp_path) -> None:  # type: ignore[no-untyped-def]
    rec = make(tmp_path)
    a = rec.save("sheet", "s1733", JPEG)
    b = rec.save("sheet", "s1733", PNG)
    c = rec.save("form", "declaration", PDF, day="2027-01-04")
    assert (a["name"], b["name"], c["name"]) == ("2026-12-05_sheet-s1733_1.jpg", "2026-12-05_sheet-s1733_2.png",
                                                 "2027-01-04_form-declaration_1.pdf")
    assert (tmp_path / "records" / "candidacy" / a["name"]).read_bytes() == JPEG
    assert rec.summary()["count"] == 3 and rec.summary()["forms"] == ["declaration"]
    assert [r["type"] for r in rec.list()] == ["image/jpeg", "image/png", "application/pdf"]


def test_names_never_come_from_the_upload(tmp_path) -> None:  # type: ignore[no-untyped-def]
    rec = make(tmp_path)
    out = rec.save("sheet", "../../.env", JPEG)
    assert out["name"] == "2026-12-05_sheet-env_1.jpg"
    assert rec.path("../../.env") is None and rec.path("2026-12-05_sheet-env_1.jpg") is not None
    assert rec.path("2026-12-05_sheet-nothere_1.jpg") is None


@pytest.mark.parametrize("kind,ref,data,day", [("photo", "s1", JPEG, ""), ("sheet", "", JPEG, ""),
                                               ("sheet", "s1", b"", ""), ("sheet", "s1", b"hello", ""),
                                               ("sheet", "s1", JPEG, "Dec 5"),
                                               ("sheet", "s1", b"\xff\xd8\xff" + b"0" * (15 * 1024 * 1024), "")])
def test_refuses_bad_input(tmp_path, kind, ref, data, day) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(ValueError):
        make(tmp_path).save(kind, ref, data, day)


async def test_api(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from aiohttp.test_utils import TestClient, TestServer

    from basil.app import BasilApp
    from basil.server import create_app
    from tests.conftest import FakeAnthropic

    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    client = TestClient(TestServer(create_app(basil)))
    await client.start_server()
    try:
        r = await client.post("/api/records/sheet/s42", data=JPEG, headers={"Content-Type": "image/jpeg"})
        saved = await r.json()
        assert r.status == 200 and saved["kind"] == "sheet" and saved["ref"] == "s42"
        listed = await (await client.get("/api/records")).json()
        assert listed["count"] == 1 and listed["sheets"] == ["s42"]
        f = await client.get(f"/api/records/file/{saved['name']}")
        assert f.status == 200 and await f.read() == JPEG and f.content_type == "image/jpeg"
        assert (await client.get("/api/records/file/..%2F..%2F.env")).status == 404
        assert (await client.post("/api/records/sheet/s42", data=b"not an image")).status == 400
    finally:
        await client.close()
        await basil.stop()
