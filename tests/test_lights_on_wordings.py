""""Are the lights on" is answered in code."""

import pytest

from basil.cos.instant import _WHICH_LIGHTS


@pytest.mark.parametrize("said", ["are the lights on", "are any of the lights still on", "are there any lights on"])
def test_lights_wordings(said: str) -> None:
    assert _WHICH_LIGHTS.match(said)


def test_turning_on_is_not_a_read() -> None:
    assert not _WHICH_LIGHTS.match("are the lights going to come on")


async def test_are_the_lights_on_answers_without_the_model(settings, fake_client) -> None:  # type: ignore[no-untyped-def]
    from basil.app import BasilApp

    app = BasilApp(settings, client=fake_client, background=False)
    try:
        reply = await app.chat("are the lights on", session="zz-test-lights")
        assert "light" in reply["text"].lower() and not fake_client.stream_calls
    finally:
        app.db.close()
