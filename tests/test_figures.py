""""Where did that number come from?": source and date for a figure in the last reply, no model call. Fakes only."""
from __future__ import annotations

from typing import Any

from basil.app import BasilApp


async def test_a_typed_figure_and_a_kpi_name_their_source(settings, fake_client) -> None:  # type: ignore[no-untyped-def]
    app = BasilApp(settings, client=fake_client, background=False)
    try:
        ask = "Basil, where did that number come from?"
        app.lastturn.private = None
        m = app.missions.add("Zz test fund", "save for a thing", target=100)
        app.missions.log_value(m["id"], 40)
        app.lastturn.record("how's the fund", {"text": "Zz test fund: 40 of 100.", "protocol": True}, 0)
        reply = (await app.chat(ask, session="zz-test", source="voice"))["text"]
        assert "Zz test fund: typed in by hand on " in reply
        app.lastturn.record("promises?", {"text": "Promises you owe: 0 late.", "protocol": True}, 0)
        reply = (await app.chat(ask, session="zz-test", source="voice"))["text"]
        assert "Promises you owe: from the open promises list, read " in reply

        async def company() -> bool:
            return False

        app.lastturn.private = company
        assert "just you" in (await app.chat(ask, session="zz-test", source="voice"))["text"]
    finally:
        app.db.close()


async def test_nothing_named_is_left_to_the_model(settings, fake_client) -> None:  # type: ignore[no-untyped-def]
    from basil.cos.figures import Figures

    app = BasilApp(settings, client=fake_client, background=False)
    try:
        figures: Any = Figures(app.db, app.clock, app.missions, app.kpis, app.lastturn)
        assert await figures.instant("where did that number come from", True) is None  # nothing said yet
        app.lastturn.record("hi", {"text": "Morning.", "protocol": True}, 0)
        assert await figures.instant("where did that number come from", True) is None
        assert await figures.instant("where did that number come from", False) is None
    finally:
        app.db.close()
