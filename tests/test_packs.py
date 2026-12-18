"""First-run packs: pick any of Home by voice, Life admin and Fitness; each chosen pack switches its features on
and a skipped pack adds nothing to the screen. Nothing is hidden until a pick is saved."""
from __future__ import annotations

import pytest
from aiohttp.test_utils import TestClient, TestServer

from basil import packs
from tests.conftest import FakeAnthropic


@pytest.fixture(autouse=True)
def _fresh(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(packs, "_switched", set())
    monkeypatch.setattr(packs, "_at_start", None)
    for pack in packs.PACKS.values():
        for flag in pack["flags"]:
            monkeypatch.delenv(flag, raising=False)
    monkeypatch.delenv(packs.ENV, raising=False)


def test_three_packs_in_plain_words_with_no_private_name() -> None:
    assert list(packs.PACKS) == ["home_voice", "life_admin", "fitness"]
    assert [p["title"] for p in packs.PACKS.values()] == ["Home by voice", "Life admin", "Fitness"]
    shown = " ".join(" ".join([p["title"], p["blurb"], *p["includes"]]) for p in packs.PACKS.values())
    assert "basil" not in shown.lower() and "claude" not in shown.lower()
    flags = [f for p in packs.PACKS.values() for f in p["flags"]]
    tabs = [t for p in packs.PACKS.values() for t in p["tabs"]]
    assert len(flags) == len(set(flags)) and len(tabs) == len(set(tabs))  # no feature or page in two packs


def test_nothing_is_hidden_until_a_pick_is_saved(db) -> None:  # type: ignore[no-untyped-def]
    assert packs.chosen(db) is None and packs.hidden_tabs(None) == []
    out = packs.status(db, {})
    assert out["picked"] is False and out["hidden_tabs"] == [] and out["show_picker"] is False
    assert packs.status(db, {packs.ENV: "on"})["show_picker"] is True  # the guide's own switch shows the picker
    assert not any(p["on"] for p in out["packs"])


def test_a_pick_shows_its_pages_and_hides_the_rest(db) -> None:  # type: ignore[no-untyped-def]
    assert packs.choose(db, ["fitness", "home_voice"]) == ["home_voice", "fitness"]  # kept in pack order
    assert packs.chosen(db) == ["home_voice", "fitness"]
    out = packs.status(db, {packs.ENV: "on"})
    assert out["hidden_tabs"] == ["Tasks"] and out["picked"] and out["show_picker"] is False
    assert [p["id"] for p in out["packs"] if p["on"]] == ["home_voice", "fitness"]
    packs.choose(db, [])  # skipping all three is a pick too: no pack page shows
    assert packs.chosen(db) == [] and packs.hidden_tabs([]) == ["Home", "Tasks", "Health"]


@pytest.mark.parametrize("bad", [None, "fitness", ["gym"], [1], {"fitness": True}, ["fitness", "nope"]])
def test_a_bad_pick_changes_nothing(db, bad) -> None:  # type: ignore[no-untyped-def]
    packs.choose(db, ["fitness"])
    with pytest.raises(ValueError):
        packs.choose(db, bad)
    assert packs.chosen(db) == ["fitness"]


def test_junk_in_the_settings_row_counts_as_no_pick(db) -> None:  # type: ignore[no-untyped-def]
    for junk in ("{not json", '"fitness"', '{"a": 1}'):
        db.set_setting(packs.KEY, junk)
        assert packs.chosen(db) is None
    db.set_setting(packs.KEY, '["fitness", "made_up"]')
    assert packs.chosen(db) == ["fitness"]


def test_a_pack_switches_its_features_on_and_back_off() -> None:
    env: dict[str, str] = {}
    assert packs.apply_env(["fitness"], env) == {"BASIL_TRAINING_LOG"} and env == {"BASIL_TRAINING_LOG": "on"}
    packs.apply_env(["home_voice"], env)
    assert env == {"BASIL_AUTOMATIONS": "on", "BASIL_HOUSEHOLD": "on", "BASIL_OFFLINE_PHONE": "on"}
    packs.apply_env([], env)
    assert env == {}
    packs.apply_env(None, env)  # never picked: nothing is switched
    assert env == {}


def test_the_owners_own_switch_is_never_touched() -> None:
    env = {"BASIL_SEARCH": "off", "BASIL_DOCS_IN": "on"}
    assert packs.apply_env(["life_admin"], env) == {"BASIL_BUSINESS_DESK", "BASIL_BILL_CHECK"}
    assert env == {"BASIL_SEARCH": "off", "BASIL_DOCS_IN": "on", "BASIL_BUSINESS_DESK": "on", "BASIL_BILL_CHECK": "on"}
    packs.apply_env([], env)  # only the one the pack switched on goes back off
    assert env == {"BASIL_SEARCH": "off", "BASIL_DOCS_IN": "on"}


def test_a_change_asks_for_a_restart_only_for_a_feature_this_build_wires_in(db, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    env: dict[str, str] = {}
    packs.apply_env(packs.chosen(db), env)  # start-up: nothing picked
    assert packs.status(db, env)["restart"] == []
    packs.apply_env(packs.choose(db, ["fitness", "home_voice"]), env)
    assert packs.status(db, env)["restart"] == ["House rules"]  # workouts by voice is read live: only house rules wait
    monkeypatch.setattr(packs, "wired_at_start", lambda flag: flag == "BASIL_TRAINING_LOG")
    assert packs.status(db, env)["restart"] == ["Workouts by voice"]  # a build that wires it names that one, no other
    packs.apply_env(packs.choose(db, []), env)  # back to what was running at start
    assert packs.status(db, env)["restart"] == []
    assert set(packs.FEATURES) == {f for p in packs.PACKS.values() for f in p["flags"]}  # every switch has a name


def test_only_house_rules_are_wired_in_at_start() -> None:
    assert [f for f in packs.FEATURES if packs.wired_at_start(f)] == ["BASIL_AUTOMATIONS"]  # a new one here needs its restart line checked


class _T:
    def __init__(self, name: str, category: str = "general") -> None:
        self.name, self.category = name, category


def test_the_map_says_which_tools_belong_to_which_pack() -> None:
    assert packs.pack_of(_T("set_light", "house")) == "home_voice"
    assert packs.pack_of(_T("log_set", "health")) == "fitness" and packs.pack_of(_T("start_gym_session", "gym")) == "fitness"
    assert packs.pack_of(_T("email_summary", "google")) == "life_admin"  # mail is Life admin's
    assert packs.pack_of(_T("inbox_scan", "tasks")) == "life_admin"
    assert packs.pack_of(_T("calendar_events", "google")) is None and packs.pack_of(_T("set_timer", "reminders")) is None
    for always in ("confirm_action", "undo_last", "speak"):  # in the house category, needed by every install
        assert packs.pack_of(_T(always, "house")) is None
    assert packs.pack_of(_T("add_task", "tasks")) is None
    named = [t for p in packs.PACKS.values() for t in p["tools"]]
    cats = [c for p in packs.PACKS.values() for c in p["tool_categories"]]
    assert len(named) == len(set(named)) and len(cats) == len(set(cats))  # no tool or category in two packs
    assert packs.PACKS["life_admin"]["set_by_hand"] == ("GOOGLE_PROVIDER=open",)
    env: dict[str, str] = {}
    packs.apply_env(["life_admin"], env)
    assert "GOOGLE_PROVIDER" not in env  # mail without Google is the owner's switch; a pick never replaces Google


def test_no_pick_offers_every_tool_and_a_pick_leaves_out_the_other_packs() -> None:
    tools = [_T("set_light", "house"), _T("log_set", "health"), _T("inbox_scan", "tasks"), _T("recall", "memory"),
             _T("add_task", "tasks")]
    assert packs.offer(None) is None
    only = packs.offer(["fitness"])
    assert only is not None and [t.name for t in tools if only(t)] == ["log_set", "recall", "add_task"]
    none = packs.offer([])
    assert none is not None and [t.name for t in tools if none(t)] == ["recall", "add_task"]


async def test_the_pick_over_the_api_and_at_the_next_start(settings, clock, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    import os

    from basil.app import BasilApp
    from basil.server import create_app

    monkeypatch.setenv(packs.ENV, "on")
    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    client = TestClient(TestServer(create_app(basil)))
    await client.start_server()
    seen: list[dict] = []

    async def heard(event) -> None:  # type: ignore[no-untyped-def]
        seen.append(event.data)

    basil.bus.subscribe("packs.changed", heard)
    try:
        first = await (await client.get("/api/packs")).json()
        assert first["show_picker"] is True and first["hidden_tabs"] == [] and len(first["packs"]) == 3
        assert (await client.post("/api/packs", json={"packs": ["everything"]})).status == 400
        assert (await client.post("/api/packs", json={})).status == 400
        assert (await (await client.get("/api/packs")).json())["picked"] is False  # a refused pick saved nothing
        out = await (await client.post("/api/packs", json={"packs": ["fitness"]})).json()
        assert out["show_picker"] is False and out["hidden_tabs"] == ["Home", "Tasks"] and out["restart"] == []
        assert os.environ.get("BASIL_TRAINING_LOG") == "on" and "BASIL_AUTOMATIONS" not in os.environ
    finally:
        await client.close()
        await basil.stop()
    assert seen and seen[-1] == {"packs": ["fitness"], "hidden_tabs": ["Home", "Tasks"]}

    monkeypatch.delenv("BASIL_TRAINING_LOG")  # a new process: the saved pick switches the feature on again
    monkeypatch.setattr(packs, "_switched", set())
    monkeypatch.setattr(packs, "_at_start", None)
    again = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    try:
        assert os.environ.get("BASIL_TRAINING_LOG") == "on"
        assert packs.status(again.db)["restart"] == [] and packs.chosen(again.db) == ["fitness"]
        names = {t.name for t in again.registry.active()}  # the saved pick decides the tools from the first turn
        assert "log_set" in names and "set_light" not in names
    finally:
        again.db.close()


async def _client(settings, clock):  # type: ignore[no-untyped-def]
    from basil.app import BasilApp
    from basil.server import create_app

    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    client = TestClient(TestServer(create_app(basil)))
    await client.start_server()
    return basil, client


async def test_saving_a_pick_changes_the_tools_the_model_gets_with_no_restart(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from basil.brain.local_engine import tools_for

    basil, client = await _client(settings, clock)
    sent = lambda: {t["name"] for t in basil.brain.tools_payload()}  # noqa: E731 - what a Claude turn is sent
    local = lambda: {t["function"]["name"] for t in tools_for(basil.registry)}  # noqa: E731 - and a local turn
    try:
        everything = sent()
        assert basil.registry.offer is None and len(basil.registry.active()) == len(basil.registry.list())
        assert {"set_light", "log_set", "email_summary", "inbox_scan", "recall"} <= everything
        assert "set_light" in local()
        # every tool the map names is a real one: a renamed tool must not fall out of its pack unnoticed
        named = {t for p in packs.PACKS.values() for t in p["tools"]} | packs.ALWAYS_ON
        assert named <= set(basil.registry.names()), sorted(named - set(basil.registry.names()))
        have = {t.category for t in basil.registry.list()}
        assert {c for p in packs.PACKS.values() for c in p["tool_categories"]} <= have

        assert (await client.post("/api/packs", json={"packs": ["fitness"]})).status == 200
        now = sent()  # the same running app, the very next turn
        assert "log_set" in now and "recall" in now and "confirm_action" in now and "add_task" in now
        assert not {"set_light", "set_lock", "email_summary", "inbox_scan"} & now
        assert "web_search" in now  # not a pack's: untouched
        assert "set_light" not in local() and "set_reminder" in local()
        out = await basil.registry.execute("list_tasks", {})  # a tool can still run; it just isn't offered
        assert not out.is_error

        assert (await client.post("/api/packs", json={"packs": ["home_voice", "life_admin"]})).status == 200
        now = sent()
        assert {"set_light", "email_summary", "inbox_scan"} <= now and "log_set" not in now
        assert (await client.post("/api/packs", json={"packs": []})).status == 200
        assert not {"set_light", "log_set", "email_summary"} & sent() and "recall" in sent()
        assert everything - sent() == {t.name for t in basil.registry.list() if packs.pack_of(t)}
    finally:
        await client.close()
        await basil.stop()


async def test_each_sample_card_works_offline_and_writes_nothing_real(settings, clock) -> None:  # type: ignore[no-untyped-def]
    basil, client = await _client(settings, clock)
    events: list[str] = []
    basil.bus.subscribe("*", lambda e: events.append(e.topic))
    house = await basil.hardware.home.get_state()
    await client.get("/api/packs")  # the test's own first connection is noted in the outbound map: not the sample's
    before, tasks = basil.db.conn.total_changes, basil.board.counts()
    try:
        cards = {}
        for pack in packs.PACKS:
            reply = await client.post("/api/packs/sample", json={"pack": pack})
            assert reply.status == 200
            cards[pack] = card = await reply.json()
            assert card["sample"] is True and card["pack"] == pack and card["title"] and card["rows"]
            assert "sample" in card["note"].lower()  # every card says it is sample data
            shown = " ".join([card["title"], card["said"], card["note"], *(r["label"] + r["value"] for r in card["rows"])])
            assert "basil" not in shown.lower() and "claude" not in shown.lower()
        assert (await client.post("/api/packs/sample", json={"pack": "gym"})).status == 400
        assert (await client.post("/api/packs/sample", json={})).status == 400

        rows = lambda p: {r["label"]: r["value"] for r in cards[p]["rows"]}  # noqa: E731
        assert rows("home_voice")["Reads as"] == 'Every day at 10:00 PM, if the garage is open: notify you: "The garage is open."'
        assert rows("home_voice")["It would"] == 'notify you: "The garage is open."'
        assert rows("life_admin")["From"] == "Sample Water Utility" and rows("life_admin")["Amount"] == "$84.12"
        assert rows("life_admin")["Due"] == "Thu, Dec 10"  # two weeks after the frozen clock's Nov 26
        assert cards["life_admin"]["draft"] == "Pay Sample Water Utility $84.12 by Thu, Dec 10"
        assert cards["fitness"]["said"] == "bench 185 for 3 sets of 5"
        assert rows("fitness")["Logged"] == "bench 3x5 @ 185 lb" and "185×5" in rows("fitness")["Record"]
        assert cards["fitness"]["rest_s"] == 180  # what the real log starts for 3x5 at 185

        assert basil.db.conn.total_changes == before  # not one row of the owner's database
        assert basil.db.query("SELECT COUNT(*) AS n FROM lift_sets")[0]["n"] == 0 and basil.board.counts() == tasks
        assert await basil.hardware.home.get_state() == house and events == []  # no device moved, nothing announced
    finally:
        await client.close()
        await basil.stop()


async def test_with_the_guide_off_nothing_new_shows(settings, clock) -> None:  # type: ignore[no-untyped-def]
    basil, client = await _client(settings, clock)
    try:
        out = await (await client.get("/api/packs")).json()
        assert out["show_picker"] is False and out["picked"] is False and out["hidden_tabs"] == [] and out["restart"] == []
        assert basil.registry.offer is None  # and every tool is offered, as before
    finally:
        await client.close()
        await basil.stop()


async def test_house_rule_sample_is_read_and_replayed_by_the_rules_engine(clock, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from basil import pack_samples
    from basil.automations.parse import parse
    from basil.automations.rule import readable

    card = await pack_samples.home_voice(clock)
    assert card["rows"][0]["value"] == readable(parse(pack_samples.HOUSE_RULE))
    assert card["rows"][-1]["value"].startswith("notify you")
    # a rule the made-up evening doesn't meet: the dry run, not the card, decides it stays quiet
    monkeypatch.setattr(pack_samples, "HOUSE_RULE", "If the garage door is open past 11 PM, tell me.")
    card = await pack_samples.home_voice(clock)
    assert card["said"].endswith("11 PM, tell me.") and card["rows"][-1]["value"].startswith("stay quiet")
