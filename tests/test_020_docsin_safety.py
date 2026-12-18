"""Documents in: the draft's safety (D17-3), ported onto the life admin pack's own routes. A broken or hostile file
never hangs or crashes the app (it is read in its own process, stopped after a time limit), its kind comes from its
bytes, nothing is there while the switch is off (404), a file over the limit is refused before it is read (413),
only the owner reads or drops documents (403), and two yeses at once add the task once. Made-up documents only."""
from __future__ import annotations

import asyncio
import time
from types import SimpleNamespace
from typing import Any

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from basil.cos import docsin, docsin_read
from basil.cos.docsin import DocsIn, text_of
from tests import docsin_hostile_files as F
from tests.test_pack_docs_in import desk, tasks  # noqa: F401  (desk is a fixture)

SLACK_S = docsin_read.TIME_LIMIT_S + 5  # the time limit, plus starting Python


@pytest.mark.parametrize("name,data,words", [
    ("bill.pdf", b"MZ\x90\x00" + b"\x00" * 500, "isn't really a PDF"),  # a program named bill.pdf
    ("note.txt", b"MZ\x90\x00" + b"\x00" * 500, "isn't really text"),
    ("note.txt", F.png(), "picture"),  # a picture's bytes under a text name
])
def test_the_kind_comes_from_the_bytes_not_the_name(name: str, data: bytes, words: str) -> None:
    text, why = text_of(name, data)
    assert text == "" and words in why


@pytest.mark.parametrize("label,data", [
    ("cut short", F.pdf()[:300]), ("pages loop", F.pdf_page_loop()), ("50,000 deep", F.pdf_deep_nesting()),
    ("too many pages", F.pdf(pages=docsin_read.MAX_PAGES + 1)), ("2 GB when unpacked", F.pdf_flate_bomb()),
])
def test_broken_and_hostile_files_never_hang_or_crash(label: str, data: bytes) -> None:
    start = time.monotonic()
    text, why = text_of("bill.pdf", data)
    assert time.monotonic() - start < SLACK_S, label
    assert text == "" and why, label


def test_a_typed_pdf_is_still_read() -> None:
    text, why = text_of("bill.pdf", F.pdf())
    assert "Amount due: $45.12" in text and why == ""


def test_a_reader_that_hangs_is_stopped_and_one_that_crashes_is_skipped() -> None:
    start = time.monotonic()
    got = docsin_read.run_limited(b"x", "tests.docsin_hostile_files:sleepy", timeout_s=1.5)
    assert "took more than" in got["note"] and time.monotonic() - start < 10
    assert "crashed" in docsin_read.run_limited(b"x", "tests.docsin_hostile_files:dies")["note"]
    assert "crashed" in docsin_read.run_limited(b"x", "os:system")["note"]  # only its own readers are ever run


# ---------------------------------------------------------------------- the routes
async def client_for(docs: DocsIn) -> TestClient:
    app = web.Application(client_max_size=25 * 1024 * 1024)
    docsin.install(app, SimpleNamespace(docs_in=docs), lambda q: False)
    client = TestClient(TestServer(app))
    await client.start_server()
    return client


def rows(db: Any) -> list[Any]:
    docs_table = db.query("SELECT name FROM sqlite_master WHERE name='doc_drafts'")
    return db.query("SELECT id FROM doc_drafts") if docs_table else []


async def test_off_nothing_is_there(desk, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.delenv(docsin.ENV, raising=False)
    client = await client_for(desk.docs)
    try:
        assert (await client.get("/api/docs-in")).status == 404
        assert (await client.post("/api/docs-in?name=a.pdf", data=F.pdf())).status == 404
        assert (await client.post("/api/docs-in/1/approve", json={})).status == 404
        assert (await client.delete("/api/docs-in/1")).status == 404
    finally:
        await client.close()
    assert rows(desk.db) == []


async def test_too_big_is_413_before_it_is_read(desk, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(docsin, "MAX_BYTES", 1000)
    monkeypatch.setattr(docsin_read.subprocess, "run", lambda *a, **k: pytest.fail("nothing should be read"))
    client = await client_for(desk.docs)
    try:
        resp = await client.post("/api/docs-in?name=big.pdf", data=b"%PDF-" + b"0" * 2000)
        assert resp.status == 413
    finally:
        await client.close()
    assert rows(desk.db) == []


async def test_two_yeses_at_once_add_the_task_once(desk) -> None:  # type: ignore[no-untyped-def]
    draft = await desk.docs.take("bill.pdf", F.pdf())
    got = await asyncio.gather(desk.docs.approve(draft["id"]), desk.docs.approve(draft["id"]), return_exceptions=True)
    assert sum(isinstance(g, ValueError) for g in got) == 1
    assert len(tasks(desk.db)) == 1
