"""Leading indicators, third slice: the "+1" row on each mission card. GET /api/leading serves the counts plus what
each mission can log by hand; POST /api/leading/log is the user's tap (and its Undo, today's latest tap only)."""
from __future__ import annotations

from pathlib import Path

import pytest

from basil.cos.leading import MANUAL, Leading, card_rows, loggable

ROOT = Path(__file__).resolve().parent.parent
CARD = (ROOT / "hud" / "src" / "components" / "MissionControl.tsx").read_text(encoding="utf-8")


def group(view: dict, mission: str) -> dict:  # type: ignore[type-arg]
    return next(g for g in view["missions"] if g["mission"] == mission)


def test_each_mission_lists_its_hand_logged_inputs_once(db, clock) -> None:  # type: ignore[no-untyped-def]
    view = Leading(db, clock).view()
    assert group(view, "school-board")["can_log"] == ["doors knocked", "flyers handed out"]
    assert group(view, "coaching")["can_log"] == ["outreach calls", "outreach messages", "posts"]
    assert group(view, "maple-ave")["can_log"] == ["boxes packed"]
    assert group(view, "strength")["can_log"] == []  # Basil counts every strength input himself
    assert set(sum((loggable(m) for m in ("school-board", "coaching", "maple-ave")), [])) == {
        n for _, n in MANUAL.values()}


def test_card_rows_word_each_input_and_tap_only_hand_logged_ones(db, clock) -> None:  # type: ignore[no-untyped-def]
    inds = [{"name": "voter conversations", "week": 4, "last": 2, "source": "auto"},
            {"name": "signature outings", "week": 0, "last": 0, "source": "auto"},
            {"name": "doors knocked", "week": 1, "last": 1, "source": "logged"}]
    rows = card_rows(inds, ["doors knocked", "flyers handed out"])
    assert [r["name"] for r in rows] == ["voter conversations", "doors knocked", "flyers handed out"]  # zeros stay off
    assert rows[0] == {"name": "voter conversations", "n": "4", "label": "voter conversations",
                       "was": "2 the week before", "tap": False}  # Basil counts those himself: no +1
    assert rows[1]["label"] == "door knocked" and rows[1]["was"] == "" and rows[1]["tap"] is True
    assert rows[2] == {"name": "flyers handed out", "n": "0", "label": "flyers handed out", "was": "", "tap": True}
    big = card_rows([{"name": "pounds lifted", "week": 11424, "last": 9800, "source": "auto"}], [])
    assert big[0]["n"] == "11,424" and big[0]["was"] == "9,800 the week before"
    assert card_rows([{"name": "sets logged", "week": 0, "last": 0, "source": "auto"}], []) == []
    # the view carries them per mission, so the HUD draws without wording anything itself
    lead = Leading(db, clock)
    lead.log("maple-ave", "boxes packed", 1)
    assert group(lead.view(), "maple-ave")["rows"] == [
        {"name": "boxes packed", "n": "1", "label": "box packed", "was": "0 the week before", "tap": True}]
    assert group(lead.view(), "strength")["rows"] == []  # nothing lifted in the fixture: the card shows no row


def test_undo_takes_back_todays_latest_tap_only(db, clock) -> None:  # type: ignore[no-untyped-def]
    lead = Leading(db, clock)
    lead.log("school-board", "doors knocked", 3)
    lead.log("school-board", "doors knocked", 1)
    doors = lambda v: next(i for i in group(v, "school-board")["indicators"] if i["name"] == "doors knocked")  # noqa: E731
    assert doors(lead.view())["week"] == 4
    assert doors(lead.undo("school-board", "Doors  Knocked"))["week"] == 3  # the 1, not the 3
    # an earlier day's log is history, not a mis-tap
    db.conn.execute("UPDATE indicator_log SET day = '2026-11-20'")
    with pytest.raises(ValueError):
        lead.undo("school-board", "doors knocked")
    with pytest.raises(ValueError):
        lead.undo("coaching", "posts")


async def test_endpoints_log_undo_and_reject(settings, fake_client) -> None:  # type: ignore[no-untyped-def]
    from aiohttp.test_utils import TestClient, TestServer

    from basil.app import BasilApp
    from basil.server import create_app

    app = BasilApp(settings, client=fake_client, background=False)
    client = TestClient(TestServer(create_app(app)))
    await client.start_server()
    try:
        got = await (await client.get("/api/leading")).json()
        assert {g["mission"] for g in got["missions"]} >= {"school-board", "coaching", "strength"}
        assert "can_log" in got["missions"][0]
        r = await client.post("/api/leading/log", json={"mission": "maple-ave", "name": "boxes packed"})
        assert r.status == 200
        boxes = [i for i in group(await r.json(), "maple-ave")["indicators"] if i["name"] == "boxes packed"]
        assert boxes and boxes[0]["week"] == 1 and boxes[0]["source"] == "logged"
        r = await client.post("/api/leading/log", json={"mission": "maple-ave", "name": "boxes packed", "undo": True})
        assert r.status == 200
        assert not [i for i in group(await r.json(), "maple-ave")["indicators"] if i["name"] == "boxes packed"]
        assert (await client.post("/api/leading/log", json={"mission": "moon", "name": "x"})).status == 400
        assert (await client.post("/api/leading/log", json={"mission": "coaching", "name": "posts", "n": 0})).status == 400
        assert (await client.post("/api/leading/log", json={"mission": "coaching", "name": "posts",
                                                            "undo": True})).status == 400
    finally:
        await client.close()
        app.db.close()


def test_mission_card_draws_the_inputs_row() -> None:
    assert 'useData<Leading>("/api/leading"' in CARD
    assert 'post("/api/leading/log", { mission: g.mission, name, undo: back })' in CARD
    assert "<Inputs g={inputs} onLogged={onLogged} />" in CARD
    assert "Inputs · last 7 days" in CARD
    # the +1 is only for inputs the user counts himself; never a verdict word on the row
    assert "r.tap &&" in CARD
    for word in ("behind", "stale", "neglected", "broken"):
        assert word not in CARD.split("function Inputs")[1].split("function Card")[0].lower()
