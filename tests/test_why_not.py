""""Why didn't that work?" answers from the last turn's record (research-alexa-gaps)."""
from __future__ import annotations

from basil.cos.lastturn import LastTurn


def turn(tools=(), protocol: bool = False, said: str = "Sorry.") -> LastTurn:  # type: ignore[no-untyped-def]
    last = LastTurn(None, lambda: 0.0)
    last.last = {"heard": "turn on the den light", "said": said, "protocol": protocol, "tools": list(tools),
                 "changed": [], "ids": []}
    return last


async def ask(last: LastTurn, text: str = "why didn't that work?"):  # type: ignore[no-untyped-def]
    return await last.instant(text, True)


async def test_names_the_tool_and_its_error() -> None:
    call = {"name": "set_light", "ok": False, "result": '{"error": "The den light isn\'t responding."}'}
    said = await ask(turn([call]))
    assert said == ('I heard: "turn on the den light". Set light failed: The den light isn\'t responding.', "last_turn")
    assert (await ask(turn([{**call, "result": "no such room"}]), "why did it fail"))[0].endswith("failed: no such room.")


async def test_an_instant_answer_is_repeated_and_a_clean_model_turn_goes_to_the_model() -> None:
    said = await ask(turn(protocol=True, said="There's no light set up for den."))
    assert said[0].endswith('I answered: "There\'s no light set up for den."')
    assert await ask(turn([{"name": "set_light", "ok": True, "result": "{}"}])) is None


async def test_shared_station_and_strangers_get_nothing_heard() -> None:
    last = turn(protocol=True)

    async def private() -> bool:
        return False
    last.private = private
    assert "just you" in (await ask(last))[0]
    assert await last.instant("why didn't that work", False) is None
