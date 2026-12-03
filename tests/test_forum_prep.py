"""Forum and debate prep: questions ranked from the user's voter talks, answers timed and tightened in code, a voice drill."""
from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from aiohttp.test_utils import TestClient, TestServer

from basil.app import BasilApp
from basil.cos.forumprep import BANK, CORE, ForumPrep, critique, is_start, tighten
from basil.cos.voter_talks import ISSUES, VoterTalks
from basil.server import create_app
from tests.conftest import FakeAnthropic

CHI = ZoneInfo("America/Chicago")
DAY = datetime(2026, 12, 10, 18, 0, tzinfo=CHI)

LONG_RAMBLE = ("Um, so, I think class size is, like, really important, you know, and I guess maybe we should "
               "probably look at it. ") * 9
GOOD = ("Class sizes are too big in our elementary schools. I will push the board to cap K-3 classes at 22 students "
        "within two years, paid for by cutting the consultant budget first.")


class Clock:
    def __init__(self) -> None:
        self.t = DAY

    def now(self):  # type: ignore[no-untyped-def]
        return self.t


class Tick:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t


@pytest.fixture
def prep(db, clock):  # type: ignore[no-untyped-def]
    clock.freeze(DAY)
    talks = VoterTalks(db, clock)
    for note in ("Mom at Riverside: class sizes are huge", "Dad at the Y: classes too crowded, phones everywhere",
                 "Grandma: worried about class sizes and the referendum"):
        talks.add(note, place="Riverside")
    return ForumPrep(db, clock, talks, time_fn=Tick())


def test_bank_covers_every_voter_issue() -> None:
    assert set(BANK) == set(ISSUES)  # a new issue in the voter log needs a question here
    assert all(q.endswith("?") for qs in BANK.values() for q in qs) and len(CORE) >= 4


def test_questions_ranked_by_what_voters_raise(prep) -> None:  # type: ignore[no-untyped-def]
    qs = prep.questions(10)
    assert qs[0]["issue"] == "class size" and qs[0]["why"] == "Raised in 3 of 3 voter conversations"
    assert qs[0]["quote"]  # a real voter's words ride along
    issues = [q["issue"] for q in qs if q["issue"]]
    assert issues[:1] == ["class size"] and set(issues) == {"class size", "phones & screens", "referendum"}
    assert qs[len(issues)]["question"] == CORE[0]  # the standing questions come after


def test_no_talks_means_standing_questions_only(db, clock) -> None:  # type: ignore[no-untyped-def]
    qs = ForumPrep(db, clock).questions(3)
    assert [q["question"] for q in qs] == list(CORE[:3]) and all(not q["issue"] for q in qs)


def test_critique_flags_the_ramble() -> None:
    c = critique(LONG_RAMBLE, issue="class size")
    assert not c["timed"] and c["verdict"] in ("over", "long") and c["seconds"] > 60
    assert c["fillers"]["um"] == 9 and c["fillers"]["like"] == 9 and c["hedges"]["i think"] == 9
    assert any("fillers" in t for t in c["tips"]) and any("hedges" in t for t in c["tips"])
    assert any("commitment" in t for t in c["tips"]) and c["on_topic"] is True
    assert c["tighter"] and "um" not in c["tighter"].lower().split() and c["saved_words"] > 20


def test_critique_praises_a_tight_answer_and_uses_the_stopwatch() -> None:
    c = critique(GOOD, seconds=42, issue="class size")
    assert c["timed"] and c["seconds"] == 42 and c["verdict"] == "tight"
    assert c["commits"] and c["on_topic"] and c["tips"] == [] and c["tighter"] == ""


def test_off_topic_long_sentence_and_short() -> None:
    long_one = " ".join(["we need to work together as a community and listen to everyone"] * 4) + "."
    c = critique(long_one, issue="transportation")
    assert c["on_topic"] is False and c["long_sentence"] and any("Split the" in t for t in c["tips"])
    assert critique("Yes. I will.", seconds=5)["verdict"] == "short"


def test_tighten_keeps_owners_words() -> None:
    out = tighten("Um, I think we should, like, fix the buses. You know, it matters.")
    assert out == "We should fix the buses. It matters."
    assert not any(w in out.lower() for w in ("um", "i think", "like", "you know"))
    assert tighten("Fix the buses.") == "Fix the buses."
    assert tighten(LONG_RAMBLE).startswith("Class size is important and we should look at it. Class size")


def test_record_and_history_trend(prep) -> None:  # type: ignore[no-untyped-def]
    assert prep.history()["count"] == 0
    with pytest.raises(ValueError):
        prep.record("Why run?", "um")
    for _ in range(5):
        prep.record(CORE[0], LONG_RAMBLE, 95)
    for _ in range(5):
        prep.record(CORE[0], GOOD, 40, issue="class size")
    h = prep.history()
    assert h["count"] == 10 and h["inside_minute"] == 5
    assert "shorter" in h["line"] and "fewer fillers" in h["line"]
    assert prep.record(CORE[1], GOOD, 99999)["timed"] is False  # an impossible stopwatch reading is ignored


def test_voice_drill(prep) -> None:  # type: ignore[no-untyped-def]
    assert is_start("Basil, forum prep") and is_start("let's practice for the debate") and not is_start("forum")
    assert prep.answer("forum prep", "automation") is None  # only a person starts a drill
    first = prep.answer("Basil, forum prep", "voice")
    assert "Class sizes keep growing" in first and "Raised in 3 of 3" in first
    assert prep.answer("what time is it", "voice") is None  # not an answer: falls through, drill stays open
    assert prep.active
    assert prep.answer("repeat", "voice").startswith("Class sizes keep growing")
    said = prep.answer(GOOD, "voice")
    # 33 words is about 13 seconds out loud: short, and the advice comes with it
    assert said.startswith("About 13 seconds. Short. Add one concrete example") and "Next:" in said
    assert prep.history()["count"] == 1
    assert prep.answer("next", "voice").startswith("Skipped.")
    done = prep.answer("stop", "voice")
    assert done.startswith("Done.") and "1 answer saved" in done and not prep.active
    assert prep.answer("how's my forum prep?", "voice").startswith("1 practice answer")


def test_drill_lapses_when_quiet(prep) -> None:  # type: ignore[no-untyped-def]
    prep.answer("forum prep", "voice")
    prep._time.t = 301.0
    assert prep.answer(GOOD, "voice") is None and not prep.active


async def test_wired_voice_api_and_switch(settings, clock) -> None:  # type: ignore[no-untyped-def]
    ai = FakeAnthropic()
    basil = BasilApp(settings, ai, clock=clock, background=False, mcp_config={})
    await basil.start()
    client = TestClient(TestServer(create_app(basil)))
    await client.start_server()
    try:
        out = await basil.chat("Basil, forum prep", session="zz-test-forum", source="hud")
        assert "Forum prep." in out["text"] and ai.stream_calls == []
        await basil.chat("stop", session="zz-test-forum", source="hud")
        data = await (await client.get("/api/forumprep")).json()
        assert data["questions"] and data["history"]["count"] == 0
        r = await client.post("/api/forumprep/answer", json={"question": CORE[0], "answer": GOOD, "seconds": 41})
        body = await r.json()
        assert r.status == 200 and body["verdict"] == "tight" and body["history"]["count"] == 1
        bad = await client.post("/api/forumprep/answer", json={"question": CORE[0], "answer": "hm"})
        assert bad.status == 400
        await client.post("/api/flags", json={"id": "23-forum-and-debate-prep", "on": False})
        assert (await client.get("/api/forumprep")).status == 404
    finally:
        await client.close()
        await basil.stop()


def test_cancel_belongs_to_a_waiting_action_not_the_drill(prep) -> None:  # type: ignore[no-untyped-def]
    from basil.cos.hold import PERSON

    me = sorted(PERSON)[0]
    waiting = [True]
    prep.busy_fn = lambda: waiting[0]
    prep.answer("forum prep", me)
    assert prep.answer("Basil, cancel", me) is None and prep.answer("never mind", me) is None and prep.active
    waiting[0] = False
    assert prep.answer("cancel", me) and not prep.active


def test_a_drill_only_listens_to_the_conversation_that_started_it(prep) -> None:  # type: ignore[no-untyped-def]
    from basil.voice.pipeline import CURRENT_CLIENT

    prep.answer("forum prep", "voice")
    assert prep.answer(GOOD, "chat") is None and prep.answer("stop", "chat") is None
    token = CURRENT_CLIENT.set("zz-test-station")
    try:
        assert prep.answer(GOOD, "voice") is None and prep.history()["line"]
    finally:
        CURRENT_CLIENT.reset(token)
    assert prep.active and "Next:" in prep.answer(GOOD, "voice")
