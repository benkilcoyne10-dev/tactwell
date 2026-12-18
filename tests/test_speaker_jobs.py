"""Every speaker's job is written down once and follows the live routing switches."""
from types import SimpleNamespace

from basil.voice.speaker_jobs import speaker_jobs


def jobs(connected=(), **kw):
    sp = SimpleNamespace(**{"conversation_device": "Speakers (EMEET", "emeet_only": True, **kw})
    return {j["name"]: j for j in speaker_jobs(sp, [{"name": n} for n in connected])}


def test_pinned_voice_never_on_the_edifier():
    out = jobs(["EDIFIER D12"])
    assert "never plays on it" in out["Edifier D12"]["job"]
    assert out["Edifier D12"]["now"] == "On this PC's Bluetooth"
    assert "every announcement" in out["Desk EMEET"]["job"]


def test_unpinned_announcements_go_to_the_edifier():
    out = jobs(emeet_only=False)
    assert "announcements" in out["Edifier D12"]["job"]
    assert out["Edifier D12"]["now"] == "Not on this PC's Bluetooth"
    assert "announcement" not in out["Desk EMEET"]["job"]
