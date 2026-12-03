"""Thermostat check (rules slice): terminals → system, C-wire, T6 Pro fit; saved to house facts."""
from __future__ import annotations

from datetime import datetime

from basil.clock import Clock
from basil.cos.housefacts import HouseFacts
from basil.cos.thermostat import assess, normalize, register_thermostat_tools
from basil.skills.registry import ToolContext, ToolRegistry
from tests.conftest import CHICAGO


def test_normalize() -> None:
    assert normalize("rc, w1 y1 g c") == ["RC", "W", "Y", "G", "C"]
    assert normalize(["O", "B", "r", "junk"]) == ["O/B", "R"]


def test_furnace_with_ac_and_c_wire() -> None:
    out = assess(["R", "C", "W", "Y", "G"])
    assert out["system"] == "furnace with central AC" and out["c_wire"] and out["fits"]
    assert "T6 Pro Z-Wave (TH6320ZW2007) fits" in out["text"]


def test_no_c_wire_runs_on_batteries() -> None:
    out = assess("R W Y G")
    assert not out["c_wire"] and out["fits"] and "AA batteries" in out["text"]


def test_heat_pump_boiler_and_edge_cases() -> None:
    assert assess(["R", "C", "Y", "G", "O"])["system"] == "heat pump"
    assert assess(["R", "C", "Y", "G", "O/B", "W2"])["system"] == "heat pump with aux heat"
    assert assess(["R", "W"])["system"].startswith("heat only")
    assert assess(["R", "C", "W", "W2", "W3", "Y", "G"])["fits"] is False
    assert assess([])["fits"] is None and "No R wire" in assess([])["text"]
    lv = assess([], line_voltage=True)
    assert lv["fits"] is False and "breaker off" in lv["text"]


async def test_tool_saves_to_house_facts(db) -> None:  # type: ignore[no-untyped-def]
    clock = Clock("America/Chicago")
    clock.freeze(datetime(2026, 12, 2, 18, tzinfo=CHICAGO))
    facts = HouseFacts(db, clock)
    reg = ToolRegistry()
    register_thermostat_tools(reg, facts)
    out = await reg.get("thermostat_check").handler({"terminals": ["R", "W", "Y", "G"], "save": True}, ToolContext())
    assert out["saved"]
    assert facts.lookup("what kind of furnace")["text"] == \
        "Furnace and its manual: Thermostat wiring: G, R, W, Y · furnace with central AC · C-wire no"


# ------------------------------------------------------------------ photo slice (vision, mocked)
import json as _json
from io import BytesIO
from types import SimpleNamespace

from basil.cos.thermostat import ThermostatReader, prepare_image
from tests.conftest import FakeAnthropic


def _photo(size: tuple[int, int] = (64, 48), fmt: str = "JPEG") -> bytes:
    from PIL import Image

    buf = BytesIO()
    Image.new("RGB", size, (200, 200, 200)).save(buf, fmt)
    return buf.getvalue()


def _read(**over) -> str:  # type: ignore[no-untyped-def]
    base = {"readable": True, "terminals": ["R", "W", "Y", "G"], "unused_terminals": ["C", "W2"],
            "line_voltage": False, "jumper": "", "loose_wires": 1, "confidence": "high", "notes": ""}
    return _json.dumps({**base, **over})


def _reader(reply: str, facts=None) -> tuple[ThermostatReader, FakeAnthropic]:  # type: ignore[no-untyped-def]
    fake = FakeAnthropic(create_replies=[reply])
    return ThermostatReader(SimpleNamespace(client=fake, model="claude-opus-5-5", ledger=None), facts), fake


def test_prepare_image_keeps_small_jpeg_and_shrinks_big_png() -> None:
    small = _photo()
    assert prepare_image(small) == (small, "image/jpeg")
    big, media = prepare_image(_photo((4000, 3000), "PNG"))
    assert media == "image/jpeg"
    from PIL import Image

    assert max(Image.open(BytesIO(big)).size) == 2000
    try:
        prepare_image(b"not an image at all")
        raise AssertionError("should refuse")
    except ValueError as exc:
        assert "JPEG or PNG" in str(exc)


async def test_photo_read_sends_image_and_saves(db) -> None:  # type: ignore[no-untyped-def]
    clock = Clock("America/Chicago")
    clock.freeze(datetime(2026, 12, 2, 18, tzinfo=CHICAGO))
    facts = HouseFacts(db, clock)
    reader, fake = _reader(_read(), facts)
    out = await reader.check(_photo(), save=True)
    call = fake.create_calls[0]
    img = call["messages"][0]["content"][0]
    assert img["type"] == "image" and img["source"]["media_type"] == "image/jpeg"
    assert call["output_config"]["format"]["type"] == "json_schema"
    assert out["system"] == "furnace with central AC" and out["c_wire"] is False and out["fits"]
    assert "1 unconnected wire in the wall bundle" in out["text"] and "AA batteries" in out["text"]
    assert out["saved"]
    assert "from a photo" in facts.lookup("what kind of furnace")["text"]
    assert "1 spare wire" in facts.lookup("what kind of furnace")["text"]


async def test_photo_unreadable_or_low_confidence_never_saves(db) -> None:  # type: ignore[no-untyped-def]
    clock = Clock("America/Chicago")
    clock.freeze(datetime(2026, 12, 2, 18, tzinfo=CHICAGO))
    facts = HouseFacts(db, clock)
    reader, _ = _reader(_read(readable=False, terminals=[]), facts)
    out = await reader.check(_photo(), save=True)
    assert out["fits"] is None and not out["saved"] and "can't make out" in out["text"]
    reader, _ = _reader(_read(confidence="low", terminals=["R", "C", "Y", "G", "O"], loose_wires=0), facts)
    out = await reader.check(_photo(), save=True)
    assert out["system"] == "heat pump" and not out["saved"] and "not sure" in out["text"]
    assert facts.list()["filled"] == 0


async def test_photo_api(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from aiohttp.test_utils import TestClient, TestServer

    from basil.app import BasilApp
    from basil.server import create_app

    fake = FakeAnthropic(create_replies=[_read(terminals=["R", "C", "W", "Y", "G"], loose_wires=0)])
    basil = BasilApp(settings, fake, clock=clock, background=False, mcp_config={})
    await basil.start()
    try:
        client = TestClient(TestServer(create_app(basil)))
        await client.start_server()
        try:
            assert (await client.post("/api/house/thermostat-photo", data=b"")).status == 400
            assert (await client.post("/api/house/thermostat-photo", data=b"junk")).status == 400
            out = await (await client.post("/api/house/thermostat-photo", data=_photo())).json()
            assert out["c_wire"] and out["fits"] and out["saved"]
            facts = await (await client.get("/api/house/facts")).json()
            assert any("from a photo" in f["value"] for f in facts["facts"])
        finally:
            await client.close()
    finally:
        await basil.stop()


def test_wiring_never_replaces_owners_furnace_note(db, clock) -> None:  # type: ignore[no-untyped-def]
    from basil.cos.thermostat import _save

    facts = HouseFacts(db, clock)
    assert _save(facts, "Thermostat wiring: R, W") and _save(facts, "Thermostat wiring: R, W, C")
    facts.set("furnace", "Carrier, serviced May")
    assert not _save(facts, "Thermostat wiring: R, W")
    assert "Carrier" in str(facts.list())
