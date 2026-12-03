"""The wall display's attention queue: only what needs the user, each with one safe tap."""
from __future__ import annotations

from datetime import date

from basil.cos.attention import build_queue

TODAY = date(2026, 11, 26)


def _queue(**kw):  # type: ignore[no-untyped-def]
    base = {"pending": [], "loops": [], "keydates": [], "packages": [], "today": TODAY}
    base.update(kw)
    return build_queue(**base)


def test_empty_sources_mean_an_empty_queue() -> None:
    assert _queue() == []


def test_only_what_needs_you_gets_in() -> None:
    items = _queue(
        loops=[{"id": 1, "what": "Send Dana the brief", "who": "Dana", "direction": "i_owe", "due": "2026-11-25"},
               {"id": 2, "what": "Lease copy", "who": "landlord", "direction": "owed_to_me", "due": "2026-11-27"},
               {"id": 3, "what": "Someday thing", "who": "", "direction": "i_owe", "due": "2026-12-20"},
               {"id": 4, "what": "No date", "who": "", "direction": "i_owe", "due": ""}],
        keydates=[{"date": "2026-11-27", "title": "Fly home", "days_left": 1},
                  {"date": "2026-12-01", "title": "Move in", "days_left": 5},
                  {"date": "2026-11-29", "title": "Return window", "days_left": 3, "time": "17:00"}],
        packages=[{"id": "a", "label": "Amazon", "tone": "warn", "when": "Late · was due Mon"},
                  {"id": "b", "label": "UPS", "tone": "", "when": "Arriving Fri"}],
    )
    titles = [i["title"] for i in items]
    assert "Someday thing" not in titles and "No date" not in titles  # not due yet / no date
    assert "Move in" not in titles  # 5 days out is outside the 3-day window
    assert "UPS" not in titles  # on time: nothing to do
    assert titles[0] == "Send Dana the brief"  # overdue loops lead
    dana = items[0]
    assert dana["detail"] == "for Dana · due yesterday" and dana["tone"] == "warn"
    assert dana["action"] == {"label": "Done", "method": "POST", "path": "/api/loops/1/close"}
    lease = next(i for i in items if i["title"] == "Lease copy")
    assert lease["detail"] == "landlord owes you · tomorrow"
    ret = next(i for i in items if i["title"] == "Return window")
    assert ret["detail"] == "in 3 days · 17:00" and "action" not in ret
    late = next(i for i in items if i["kind"] == "package")
    assert late["action"]["path"] == "/api/packages/a/dismiss"


def test_confirmations_come_first_and_can_never_be_confirmed_with_one_tap() -> None:
    items = _queue(pending=[{"id": "x1", "kind": "unlock", "description": "Unlock the front door", "created": 0},
                            {"id": "x2", "kind": "garage_open", "description": "Open the garage", "created": 0}],
                   loops=[{"id": 9, "what": "Overdue", "who": "", "direction": "i_owe", "due": "2026-11-20"}])
    assert [i["kind"] for i in items[:2]] == ["confirmation", "confirmation"]
    for it in items:
        path = it.get("action", {}).get("path", "")
        assert "/confirm" not in path.replace("/confirmations/", "/c/")  # never the confirm endpoint
    unlock = items[0]
    assert unlock["action"]["path"] == "/api/confirmations/x1/cancel"
    assert unlock["open"] == "?chat"  # the yes happens in chat, behind the normal gate
    assert items[2]["detail"] == "6 days past date"


async def test_attention_api(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from aiohttp.test_utils import TestClient, TestServer

    from basil.app import BasilApp
    from basil.server import create_app
    from tests.conftest import FakeAnthropic

    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    client = TestClient(TestServer(create_app(basil)))
    await client.start_server()
    try:
        today = clock.now().date().isoformat()
        await basil.loops.add("Call the clerk", "clerk", "i_owe", today)
        basil.keydates.add(today, "zz-test deadline", "17:00")
        body = await (await client.get("/api/attention")).json()
        assert body["count"] == len(body["items"])
        titles = [i["title"] for i in body["items"]]
        assert "Call the clerk" in titles and "zz-test deadline" in titles
        loop = next(i for i in body["items"] if i["title"] == "Call the clerk")
        # the one tap works end to end and the item leaves the queue
        assert (await client.post(loop["action"]["path"], json={})).status == 200
        after = await (await client.get("/api/attention")).json()
        assert "Call the clerk" not in [i["title"] for i in after["items"]]
    finally:
        await client.close()
        await basil.stop()


def test_a_date_opens_the_today_tab() -> None:
    got = _queue(keydates=[{"date": "2026-11-27", "title": "Fly home", "days_left": 1}])
    assert got[0]["open"] == "?tab=Today"
