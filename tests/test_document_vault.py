"""Document vault: The user's house papers, searched by question (basil/tools/documents.py)."""
from __future__ import annotations

import asyncio
import zipfile
from datetime import date
from types import SimpleNamespace

import pytest

from basil.brain.taint import UNTRUSTED_TOOLS
from basil.skills.registry import ToolContext, ToolRegistry
from basil.tools.documents import PAGES_PER_READ, VaultReader, expiring, expiry_answer, listing, register_document_tools, search
from basil.tools.files import Workspace


def test_a_question_finds_the_passage_and_names_what_it_could_not_read(tmp_path) -> None:
    ws = Workspace(tmp_path)
    assert search(ws, "furnace warranty")["documents_read"] == 0  # the folder is made on first use
    vault = tmp_path / "vault"
    (vault / "furnace.txt").write_text("Furnace\nModel X100\nThe parts warranty ends March 3, 2031.\n", "utf-8")
    with zipfile.ZipFile(vault / "insurance.docx", "w") as z:
        z.writestr("word/document.xml", "<w:p><w:t>Home policy</w:t></w:p>"
                                        "<w:p><w:t>Deductible &amp; premium: $1,000</w:t></w:p>")
    (vault / "closing.pdf").write_bytes(b"%PDF-1.7")
    (vault / "broken.docx").write_bytes(b"not a zip")
    (tmp_path / "outside.txt").write_text("furnace warranty, but not in the vault", "utf-8")

    out = search(ws, "When does the furnace warranty end?")
    assert [m["file"] for m in out["matches"]] == ["furnace.txt"]
    assert "March 3, 2031" in out["matches"][0]["passage"]
    assert out["documents_read"] == 2 and out["could_not_read"] == ["broken.docx", "closing.pdf"]
    assert search(ws, "what's the home policy deductible?")["matches"][0]["passage"].endswith(
        "Deductible & premium: $1,000")
    assert search(ws, "dishwasher manual")["matches"] == []


def _pdf(path, *pages: str) -> None:  # type: ignore[no-untyped-def]
    """A small real PDF: one line of Helvetica per page, an empty string for a page with no text (a scan)."""
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    writer = PdfWriter()
    for line in pages:
        page = writer.add_blank_page(612, 792)
        if not line:
            continue
        font = DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
                                 NameObject("/BaseFont"): NameObject("/Helvetica")})
        page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)})})
        stream = DecodedStreamObject()
        stream.set_data(f"BT /F1 12 Tf 72 720 Td ({line}) Tj ET".encode())
        page[NameObject("/Contents")] = writer._add_object(stream)
    writer.write(path)


def test_pdfs_are_searched_and_scanned_or_locked_ones_are_named(tmp_path) -> None:
    from pypdf import PdfWriter

    ws = Workspace(tmp_path)
    vault = tmp_path / "vault"
    vault.mkdir()
    _pdf(vault / "closing.pdf", "The roof warranty ends June 1, 2040.", "")
    _pdf(vault / "scan.pdf", "")
    locked = PdfWriter()
    locked.add_blank_page(612, 792)
    locked.encrypt("secret", algorithm="RC4-128")
    locked.write(vault / "locked.pdf")

    out = search(ws, "when does the roof warranty end?")
    assert out["matches"][0]["file"] == "closing.pdf" and "June 1, 2040" in out["matches"][0]["passage"]
    assert out["documents_read"] == 1
    assert out["could_not_read"] == ["closing.pdf (1 of its pages had no readable text)", "locked.pdf", "scan.pdf"]
    # scanned pages are counted and priced before anything is ever sent to a model; a locked file has no count
    assert out["scans"] == [{"file": "closing.pdf", "pages": 1, "est_usd": 0.01},
                            {"file": "scan.pdf", "pages": 1, "est_usd": 0.01}]

    _pdf(vault / "closing.pdf", "The roof warranty ends July 9, 2041, as amended.")  # a changed file is re-read
    assert "July 9, 2041" in search(ws, "roof warranty")["matches"][0]["passage"]


async def test_scans_are_read_only_when_asked_paid_for_once_and_then_searchable(tmp_path) -> None:
    ws = Workspace(tmp_path)
    vault = tmp_path / "vault"
    vault.mkdir()
    _pdf(vault / "scan.pdf", *[""] * (PAGES_PER_READ + 2))
    saved: dict[str, str] = {}
    db = SimpleNamespace(get_setting=lambda k, d=None: saved.get(k, d), set_setting=saved.__setitem__)
    replies = ["The furnace warranty ends May 5, 2033.", "UNREADABLE"]
    sent: list[dict] = []

    async def create(**kw):  # type: ignore[no-untyped-def]
        sent.append(kw)
        if len(sent) > PAGES_PER_READ:
            raise RuntimeError("offline")
        text = replies[len(sent) - 1] if len(sent) <= len(replies) else "Page text."
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=text)], stop_reason="end_turn",
                               usage={"input_tokens": 3000, "output_tokens": 700}, model=None)

    spent: list[str] = []
    analyzer = SimpleNamespace(client=SimpleNamespace(messages=SimpleNamespace(create=create)),
                               over_budget=lambda: True,
                               ledger=SimpleNamespace(record=lambda m, u, p: spent.append(p) or 0.013))
    reader = VaultReader(ws, db, analyzer)

    assert search(ws, "furnace warranty", db=db)["matches"] == [] and not sent  # asking never spends
    row = listing(ws, db)["documents"][0]
    assert (row["to_read"], row["next_pages"], row["next_usd"]) == (12, 10, 0.13)
    with pytest.raises(ValueError, match="budget"):
        await reader.read("scan.pdf")
    with pytest.raises(KeyError):
        await reader.read("../outside.pdf")
    assert not sent

    analyzer.over_budget = lambda: False
    first, second = await asyncio.gather(reader.read("scan.pdf"), reader.read("scan.pdf"))  # a double tap
    assert first == {"read": 10, "spent_usd": 0.13, "stopped": "", "left": 2}
    assert second["read"] == 0 and second["stopped"] and second["left"] == 2  # went on to page 11, then offline
    assert len(sent) == 11 and spent == ["documents"] * 10
    assert sent[0]["messages"][0]["content"][0]["source"]["media_type"] == "application/pdf"

    out = search(ws, "when does the furnace warranty end?", db=db)
    assert "May 5, 2033" in out["matches"][0]["passage"]
    assert out["could_not_read"] == ["scan.pdf (3 of its pages had no readable text)"]  # 2 unread, 1 unreadable
    row = listing(ws, db)["documents"][0]
    assert (row["claude_read"], row["unreadable"], row["to_read"]) == (9, 1, 2)


async def test_the_screen_s_routes_list_search_and_refuse_a_file_outside_the_vault(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from aiohttp.test_utils import TestClient, TestServer

    from basil.app import BasilApp
    from basil.server import create_app
    from tests.conftest import FakeAnthropic

    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    client = TestClient(TestServer(create_app(basil)))
    await client.start_server()
    try:
        (basil.workspace.path("vault")).mkdir(parents=True, exist_ok=True)
        (basil.workspace.path("vault") / "roof.txt").write_text("The roof warranty ends June 1, 2040.", "utf-8")
        body = await (await client.get("/api/documents?q=roof+warranty")).json()
        assert body["documents"][0]["file"] == "roof.txt" and "June 1, 2040" in body["matches"][0]["passage"]
        assert (await client.post("/api/documents/read", json={"file": "../x.pdf"})).status == 404
        assert (await client.post("/api/documents/read", json={"file": "roof.txt"})).status == 400
        assert (await client.post("/api/documents/read", data=b"nope")).status == 400
        assert not any("document" in t and "read" in t for t in basil.registry.names())  # no tool can spend
    finally:
        await client.close()
        await basil.stop()


async def test_the_tool_reads_and_its_text_counts_as_other_people_s_words(tmp_path) -> None:
    registry = ToolRegistry()
    register_document_tools(registry, Workspace(tmp_path))
    out = (await registry.execute("search_documents", {"question": "roof warranty"}, ToolContext())).data
    assert out["matches"] == [] and out["folder"].endswith("vault")
    assert "search_documents" in UNTRUSTED_TOOLS


def test_a_paper_that_expires_soon_is_said_and_a_newer_one_retires_it(tmp_path) -> None:
    ws = Workspace(tmp_path)
    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / "insurance card 2026.txt").write_text("Effective 1/1/2026\nExpiration date: 01/05/2027", "utf-8")
    (vault / "registration.txt").write_text("Expires June 1, 2027", "utf-8")
    (vault / "license.txt").write_text("Valid through 2 Jan 2027. Model expiry unknown.", "utf-8")
    today = date(2026, 12, 12)
    assert [i["text"] for i in expiring(ws, None, today)] == [
        "license.txt says it expires on January 2, 21 days out.",
        "insurance card 2026.txt says it expires on January 5, 24 days out."]
    (vault / "insurance card 2027.txt").write_text("Exp. date 01/05/28", "utf-8")
    assert [i["key"] for i in expiring(ws, None, today)] == ["paper:license.txt:2027-01-02"]
    assert expiring(ws, None, date(2027, 1, 3)) == []  # past dates are not repeated
    assert expiry_answer(ws, None, "When does my insurance card expire?", today) == (
        "insurance card 2027.txt says it expires on January 5, 2028.")
    assert "expired on June 1, 2027" in expiry_answer(ws, None, "when does the registration run out", date(2028, 1, 1))
    assert expiry_answer(ws, None, "when does my passport expire?", today) is None


@pytest.mark.parametrize("line", ["EXP DATE 12/31/2026", "Exp: 12-31-2026", "Expires Dec. 31st, 2026",
                                  "Valid until 31st December 2026", "Expiration date: December 31 2026"])
def test_card_style_expiry_dates_are_read(tmp_path, line) -> None:
    (tmp_path / "vault").mkdir()
    (tmp_path / "vault" / "card.txt").write_text(line, "utf-8")
    assert [i["key"] for i in expiring(Workspace(tmp_path), None, date(2026, 12, 12))] == ["paper:card.txt:2026-12-31"]


def test_sept_is_a_month_and_exp_inside_a_word_is_not_a_date(tmp_path) -> None:
    (tmp_path / "vault").mkdir()
    (tmp_path / "vault" / "a.txt").write_text("Expires Sept. 30, 2027", "utf-8")
    (tmp_path / "vault" / "b.txt").write_text("Expo 09/30/2027. Experience 09/30/2027", "utf-8")
    keys = [i["key"] for i in expiring(Workspace(tmp_path), None, date(2027, 9, 20))]
    assert keys == ["paper:a.txt:2027-09-30"]
