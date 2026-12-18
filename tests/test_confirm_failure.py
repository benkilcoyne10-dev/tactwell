"""A confirmed action whose executor raises is reported to the user, not swallowed, and can't be run twice."""
import pytest

from basil.security import ConfirmationError, ConfirmationManager


async def test_a_confirmed_action_that_raises_says_so_and_does_not_run_again() -> None:
    runs: list[int] = []

    async def offline() -> None:
        runs.append(1)
        raise OSError("secret-host unreachable")

    gate = ConfirmationManager()
    action = gate.request("calendar", "add dinner to your calendar", {}, offline, turn_id=1)
    with pytest.raises(ConfirmationError) as said:
        await gate.confirm(action.id, source="voice", turn_id=2, words="confirm")
    assert "may not have happened: add dinner to your calendar" in str(said.value)
    assert "secret-host" not in str(said.value)  # the error's own text stays in the log
    assert "may not have happened" in gate.done_note(action.id)
    with pytest.raises(ConfirmationError, match="already confirmed"):
        await gate.confirm(action.id, source="voice", turn_id=3, words="confirm")
    assert runs == [1]
