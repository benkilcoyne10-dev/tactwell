"""A new install hides player notes, coaching hours and the content calendar too; an install with data keeps them."""
from __future__ import annotations

import json
from pathlib import Path

from basil import generic
from basil.db import Database
from tests.test_generic import settings_for, started

ASKS = ("my coaching hours are tuesdays and thursdays 4 to 7", "what times can I offer?",
        "what should I post this week?", "player note for Jake: good footwork today", "player notes for Jake")
SAYS = ("coaching", "post", "noted for", "player note", "jake")


async def replies(web) -> list[str]:  # type: ignore[no-untyped-def]
    out = []
    for i, text in enumerate(ASKS):
        resp = await web.post("/api/chat", json={"text": text, "session": f"h{i}"})
        out.append((await resp.json()).get("text", ""))
    return out


async def test_a_new_install_does_not_answer_them(tmp_path: Path) -> None:
    app, web = await started(tmp_path)
    try:
        assert app.generic
        names = {t.name for t in app.registry.list()}
        assert not names & {"coaching_times", "content_calendar"}, names & {"coaching_times", "content_calendar"}
        for text, reply in zip(ASKS, await replies(web)):
            assert not any(w in reply.lower() for w in SAYS), (text, reply)
        assert not app.db.query("SELECT * FROM player_notes")
        assert app.db.get_setting("booking.hours", "") in ("", None)
    finally:
        await web.close()
        await app.stop()


async def test_an_install_with_data_still_has_them(tmp_path: Path) -> None:
    db = Database(settings_for(tmp_path).db_path)
    db.set_setting("anything", json.dumps(1))
    db.close()
    app, web = await started(tmp_path)
    try:
        assert not app.generic
        assert {"coaching_times", "content_calendar"} <= {t.name for t in app.registry.list()}
        said = await replies(web)
        assert said[3].lower().startswith("noted for jake"), said[3]
        assert any("coaching" in s.lower() or "tuesday" in s.lower() for s in said[:2]), said[:2]
    finally:
        await web.close()
        await app.stop()


def test_the_three_are_listed() -> None:
    assert {"booking", "contentcalendar", "player_notes"} <= set(generic.QUIET)
    assert {"coaching_times", "content_calendar"} <= set(generic.TOOLS)
