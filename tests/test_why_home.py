""""Why do you think I'm home?" names each signal and which one decided."""

from types import SimpleNamespace

import pytest

from basil.clock import Clock
from basil.cos.instant import _WHY_HOME, Instant


@pytest.mark.parametrize("said", ["why do you think I'm home", "why does it say i am away",
                                  "what makes you think i'm not at home"])
def test_wordings(said: str) -> None:
    assert _WHY_HOME.match(said)


def test_other_questions_are_left_alone() -> None:
    assert not _WHY_HOME.match("why do you think i'm tired")


def _instant(house: dict, **presence: object) -> Instant:
    clock = Clock()
    now = clock.now().timestamp()

    class Home:
        async def get_state(self) -> dict:
            return house

    out = Instant(clock, home=Home(), mode_fn=lambda: "live")
    out.presence = SimpleNamespace(**{"state": "home", "since": now, "phone": "away", "phone_since": now,
                                      "via": "house", **presence})
    return out


async def test_signals_told_apart_and_offline_named() -> None:
    state = {"rooms": {"kitchen": {"name": "Kitchen", "motion": True, "last_motion": "2026-01-01T10:00:00+00:00"},
                       "office": {"name": "Office", "motion": False, "motion_unreadable": True}},
             "doors": {"front": {"name": "Front door", "open": False, "changed_at": "2026-01-01T09:00:00+00:00"},
                       "slider": {"name": "Back slider", "open": None}}}
    said = await _instant(state).answer("why do you think I'm home?", True)
    assert said is not None
    for want in ("I have you as home since", "Your phone has read away since", "motion in the kitchen now",
                 "the front door closed at", "The office sensor is offline.", "The back slider sensor is offline.",
                 "sensors decided it, not your phone."):
        assert want in said, said


async def test_no_house_and_no_phone_claims_nothing() -> None:
    said = await _instant({"connected": False}, state="unknown", phone="unknown", via="").answer(
        "why do you think I'm home?", True)
    assert said == ("I don't know whether you're home right now. I can't see your phone right now. "
                    "The house isn't connected, so I have no motion or door readings.")


async def test_app_answers_without_the_model(settings, fake_client) -> None:  # type: ignore[no-untyped-def]
    from basil.app import BasilApp

    app = BasilApp(settings, client=fake_client, background=False)
    try:
        reply = await app.chat("why do you think I'm home?", session="zz-test-why-home")
        assert "phone" in reply["text"] and not fake_client.stream_calls
    finally:
        app.db.close()
