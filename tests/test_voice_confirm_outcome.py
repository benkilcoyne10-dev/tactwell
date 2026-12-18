"""A spoken "confirm" says "Done." only when the action was really done."""
from basil.voice.pipeline import spoken_outcome


def test_done_is_done() -> None:
    for result in (None, "ok", {"status": "done"}, {"status": "done", "exit": 0}, {"status": "sent"}):
        assert spoken_outcome(result, "lock up") == "Done. Lock up."


def test_refused_running_and_unknown_read_their_own_words() -> None:
    assert spoken_outcome({"status": "refused", "reason": "That's on the never list."}, "x") == "That's on the never list."
    assert spoken_outcome({"status": "running", "summary": "Started: updates."}, "x") == "Started: updates."
    assert spoken_outcome({"status": "unknown", "summary": "No report yet."}, "x") == "No report yet."
    assert spoken_outcome({"status": "failed"}, "text Sam") == "That didn't work: text Sam."


def test_a_command_that_errors_or_times_out_is_not_done() -> None:
    assert spoken_outcome({"status": "done", "exit": 1}, "run it") == "That ended with an error: run it."
    assert spoken_outcome({"status": "done", "exit": None}, "run it") == "That didn't finish: run it."
