"""Unblock Basil: the list of what waits on the user, and writing his answer back to the queue."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest

from basil.claude_inbox import ClaudeInbox
from basil.roadmap import Roadmap, parse, pick_next
from basil.unblock import MARK, Unblock, _what, answer_words

BACKLOG = (
    "# Roadmap\r\n\r\n"
    "## 1. Things\r\n"
    "- [ ] [AUDIT] **Nightly review**: (every night) a (needs the user: …) whose blocker is gone loses the mark. {S, NOW} ★★★★★\r\n"
    "- [ ] [BUILD] **Home box**: The user's move to the box. Second sentence. (needs the user: the box (128 GB)) {L, Q1} ★★★★\r\n"
    "- [ ] [BUILD] **VBOC brief**: a brief for Dana. (needs the user: book the VBOC call) {S, DEC} ★★ [src](https://example.org)\r\n"
    "- [x] [BUILD] **Shipped**: done. (needs the user: nothing now) {S, NOW} ★\r\n"
    "- [~] ~~Dropped~~: gone. (needs the user: nothing) {S, NOW} ★\r\n"
    "- [ ] [BUILD] **Free to build**: no mark. {S, NOW} ★\r\n"
)


class Db:
    def __init__(self):
        self.values = {}

    def get_setting(self, key, default=None):
        return self.values.get(key, default)

    def set_setting(self, key, value):
        self.values[key] = value


class Clock:
    def now(self):
        return datetime(2026, 11, 30, 8, 0)


@pytest.fixture
def setup(tmp_path: Path):
    path = tmp_path / "BACKLOG.md"
    path.write_bytes(BACKLOG.encode("utf-8"))
    roadmap = Roadmap(path, Db())
    inbox = ClaudeInbox(tmp_path / "claude_requests", tmp_path / "CHANGELOG_AUTO.md")
    return path, roadmap, inbox, Unblock(roadmap, inbox, Clock())


def test_lists_only_open_marked_items_soonest_first_in_second_person(setup):
    _, _, _, unblock = setup
    items = unblock.waiting()
    assert [i["name"] for i in items] == ["VBOC brief", "Home box"]
    assert items[0] == {"id": "1-vboc-brief", "kind": "roadmap", "name": "VBOC brief", "ask": "Book the VBOC call",
                        "releases": "a brief for Dana"}
    assert items[1]["ask"] == "The box (128 GB)"
    assert "the user" not in items[1]["releases"] and "Second sentence" not in items[1]["releases"]


def test_what_it_releases_skips_the_note_and_the_quote_in_front():
    assert _what('the user (2026-11-28): "make it look expensive". One design system. More.') == "One design system."
    assert _what("(the user asked 2026-11-27) an Android companion app: a wake word. v1 built.") == (
        "an Android companion app: a wake word.")
    assert _what("a brief for Dana. ") == "a brief for Dana."


def test_an_answer_replaces_only_that_mark_stars_it_and_returns_it_to_the_queue(setup):
    path, roadmap, _, unblock = setup
    assert unblock.answer("1-vboc-brief", "Booked for Dec 8; I want the loan basics") == "Starred and back in the build queue"
    raw = path.read_bytes()
    assert b"(the user answered Nov 30: Booked for Dec 8; I want the loan basics) {S, DEC}" in raw
    assert raw == BACKLOG.encode("utf-8").replace(
        "(needs the user: book the VBOC call)".encode(),
        "(the user answered Nov 30: Booked for Dec 8; I want the loan basics)".encode())  # CRLF and the rest untouched
    assert roadmap.starred() == ["1-vboc-brief"]
    assert [i["id"] for i in unblock.waiting()] == ["1-home-box"]
    sections = parse(raw.decode("utf-8"))
    pick, _ = pick_next(sections, roadmap.starred(), [], skip=["1-nightly-review"])
    assert pick["id"] == "1-vboc-brief"


def test_done_without_words_and_a_second_answer(setup):
    path, _, _, unblock = setup
    unblock.answer("1-home-box", done=True)
    assert "(the user answered Nov 30: done) {L, Q1}" in path.read_text(encoding="utf-8")
    with pytest.raises(ValueError, match="isn't waiting"):
        unblock.answer("1-home-box", "again")


def test_nothing_is_written_without_an_answer_or_for_unmarked_items(setup):
    path, roadmap, _, unblock = setup
    for item, words in (("1-vboc-brief", "  "), ("1-free-to-build", "go"), ("1-shipped", "go"), ("9-nope", "go"),
                        ("1-nightly-review", "go")):
        with pytest.raises(ValueError):
            unblock.answer(item, words)
    assert path.read_bytes() == BACKLOG.encode("utf-8") and roadmap.starred() == []


def test_an_answer_cannot_forge_tags_marks_or_new_lines(setup):
    path, _, _, unblock = setup
    nasty = "yes) {S, NOW} ★★★★★\n- [ ] **Evil**: (needs the user: x) (every night) `run`"
    words = answer_words(nasty)
    assert not set("(){}*★`\n") & set(words) and "needs owner" not in words.lower()
    unblock.answer("1-vboc-brief", nasty)
    items = parse(path.read_text(encoding="utf-8"))[0]["items"]
    assert len(items) == 6
    vboc = next(i for i in items if i["id"] == "1-vboc-brief")
    assert vboc["stars"] == 2 and vboc["when"] == "DEC" and "(every night)" not in vboc["desc"]
    assert not MARK.search(vboc["desc"])
    assert len(answer_words("a" * 900)) == 200


def test_a_needs_you_request_is_listed_first_and_requeued_with_his_answer(setup):
    _, _, inbox, unblock = setup
    rec = inbox.add("Make the wall card bigger")
    inbox.close(rec["id"], "needs-you", "Which wall card: weather or missions?")
    first = unblock.waiting()[0]
    assert first["kind"] == "request" and first["ask"] == "Which wall card: weather or missions?"
    assert first["name"] == "Make the wall card bigger"
    assert unblock.answer(first["id"], "missions") == "Back in Claude's queue"
    queued = inbox.queue()
    assert len(queued) == 1 and "the user answered: missions" in queued[0]["request"]
    assert "Make the wall card bigger" in queued[0]["request"]
    assert all(i["kind"] == "roadmap" for i in unblock.waiting())


def test_no_basil_tool_can_answer():
    tools = Path(__file__).resolve().parent.parent / "basil" / "tools"
    assert not [p.name for p in tools.glob("*.py") if "unblock" in p.read_text(encoding="utf-8").lower()]


def test_the_real_backlog_lists_questions():
    real = Path(__file__).resolve().parent.parent / "BACKLOG.md"
    unblock = Unblock(Roadmap(real, Db()), None, Clock())
    for item in unblock.waiting():
        assert item["ask"] and "…" != item["ask"] and item["name"] != "Nightly review"


async def test_the_endpoints_read_and_answer(settings, clock, tmp_path: Path):
    from aiohttp.test_utils import TestClient, TestServer

    from basil.app import BasilApp
    from basil.server import create_app
    from tests.conftest import FakeAnthropic

    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    basil.roadmap.path = tmp_path / "BACKLOG.md"  # never the real roadmap
    basil.roadmap.path.write_bytes(BACKLOG.encode("utf-8"))
    client = TestClient(TestServer(create_app(basil)))
    await client.start_server()
    try:
        listed = await (await client.get("/api/unblock")).json()
        assert [i["id"] for i in listed["items"]] == ["1-vboc-brief", "1-home-box"]
        for bad in ({}, {"id": 7}, {"id": "1-vboc-brief"}, {"id": "1-vboc-brief", "answer": ["x"]}):
            assert (await client.post("/api/unblock", json=bad)).status == 400
        ok = await (await client.post("/api/unblock", json={"id": "1-vboc-brief", "done": True})).json()
        assert ok["line"] == "Starred and back in the build queue"
        assert [i["id"] for i in ok["items"]] == ["1-home-box"]
    finally:
        await client.close()
        await basil.stop()
