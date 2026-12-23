"""The guides name real things: every command, setting, file and page they tell a person to use is in the code."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from basil.__main__ import build_parser
from basil.music import NoMusic

ROOT = Path(__file__).resolve().parent.parent
GUIDES = ("docs/PHONE.md", "docs/LINUX.md", "docs/HOSTING.md", "docs/ADDING-A-SERVICE.md", "docs/PRIVACY.md")
NOT_OURS = {"HF_HUB_OFFLINE"}  # read by the speech model's own library


def read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


@pytest.mark.parametrize("guide", GUIDES)
def test_every_command_setting_and_file_exists(guide: str) -> None:
    text = read(guide)
    commands = next(a for a in build_parser()._actions if a.dest == "command").choices
    for said in re.findall(r"python -m basil ([a-z][a-z-]+)", text):
        assert said in commands, f"python -m basil {said}"
    known = read(".env.example") + read("docker-compose.yml") + "".join(
        p.read_text(encoding="utf-8") for d in ("basil", "scripts") for p in (ROOT / d).rglob("*.py"))
    for name in set(re.findall(r"\b(?:BASIL|TACTWELL|HARDWARE|ANTHROPIC|HF)_[A-Z_]+\b", text)) - NOT_OURS:
        assert name in known, name
    for path in re.findall(r"`((?:basil|hud|scripts|tests|mobile)/[\w./-]+)`", text):
        assert (ROOT / path).exists(), path


def test_the_phone_guide_names_the_pages_as_the_screen_does() -> None:
    text = read("docs/PHONE.md")
    assert "**Settings**, **This phone**" in text and "**Assistant**, **Systems**, **Device keys**" in text
    assert re.search(r'key: "Connections", label: "Settings"', read("hud/src/App.tsx"))
    assert 'label: "This phone"' in read("hud/src/components/Mcp.tsx")
    assert 'label: "Systems"' in read("hud/src/components/BasilPage.tsx") and "Device keys" in read("hud/src/components/DeviceKeysCard.tsx")
    assert "Connect a phone" in read("hud/src/components/PhoneSetup.tsx")


def test_the_music_guide_matches_the_class_it_sends_you_to() -> None:
    from basil.music import SERVICES
    assert "finish_login" in dir(NoMusic) and "instant" in dir(NoMusic) and "spotify" in SERVICES


def test_the_privacy_guide_lists_every_host_a_new_install_can_reach() -> None:
    """Hosts the shipped code calls, by the module that calls them."""
    text = read("docs/PRIVACY.md")
    for host, module in (("alphacephei.com", "basil/voice/wakemodel.py"), ("ollama.com", "basil/localsetup.py"),
                         ("open-meteo.com", "basil/integrations/weather.py"), ("i.scdn.co", "basil/server.py"),
                         ("api.osv.dev", "basil/cos/securitywatch.py"), ("flightstats.com", "basil/cos/flightwatch.py"),
                         ("elevenlabs.io", "basil/voice/tts.py")):
        assert host in read(module) and host in text, host
