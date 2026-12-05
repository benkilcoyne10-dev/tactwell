"""Docker first run: a container has no time zone, so the user is told to set one (smoke test of 1.2's image)."""
from __future__ import annotations

from pathlib import Path

from basil.clock import container_time_zone_note

ROOT = Path(__file__).resolve().parents[1]


def test_container_without_time_zone_is_told_to_set_one():
    note = container_time_zone_note("", env={}, in_container=True)
    assert "BASIL_TIMEZONE" in note and "UTC" in note


def test_no_note_when_a_zone_is_set_or_outside_a_container():
    assert container_time_zone_note("America/Chicago", env={}, in_container=True) == ""
    assert container_time_zone_note("", env={"TZ": "Europe/Berlin"}, in_container=True) == ""
    assert container_time_zone_note("", env={}, in_container=False) == ""


def test_image_runs_as_an_ordinary_user():
    lines = [ln.strip() for ln in (ROOT / "Dockerfile").read_text(encoding="utf-8").splitlines()]
    users = [ln for ln in lines if ln.startswith("USER ")]
    assert users and users[-1] not in ("USER root", "USER 0")
    assert lines.index(users[-1]) < lines.index(next(ln for ln in lines if ln.startswith("CMD ")))


def test_compose_reaches_ollama_on_the_host_and_keeps_the_port_local():
    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert "host.docker.internal:host-gateway" in compose
    assert '"127.0.0.1:8765:8765"' in compose


def test_the_app_tells_a_container_user_once_when_no_zone_is_set(settings, monkeypatch):
    from basil.app import BasilApp
    from tests.conftest import FakeAnthropic

    monkeypatch.setenv("container", "docker")
    monkeypatch.delenv("TZ", raising=False)
    settings.timezone = ""  # the test profile file doesn't exist, so it names no zone either
    basil = BasilApp(settings, FakeAnthropic(), background=False, mcp_config={})
    assert [n for n in basil.startup_notes if "BASIL_TIMEZONE" in n] == [container_time_zone_note("", {}, True)]

    settings.timezone = "America/Chicago"
    again = BasilApp(settings, FakeAnthropic(), background=False, mcp_config={})
    assert not [n for n in again.startup_notes if "BASIL_TIMEZONE" in n]
