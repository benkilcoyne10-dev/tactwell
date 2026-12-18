"""Long-finished requests leave the folder that every list call parses, and nothing is lost."""
from datetime import datetime, timezone

from basil.claude_inbox import ARCHIVE_S, ClaudeInbox


def make(tmp_path):
    clock = [1_800_000_000.0]
    inbox = ClaudeInbox(tmp_path / "claude_requests", time_fn=lambda: clock[0],
                        now_fn=lambda: datetime.fromtimestamp(clock[0], timezone.utc))
    return inbox, clock


def test_only_long_finished_requests_are_archived(tmp_path):
    inbox, clock = make(tmp_path)
    done = inbox.add("make the font bigger")["id"]
    unheard = inbox.add("tidy the Today card")["id"]
    asking = inbox.add("change the colour")["id"]
    answered = inbox.add("move the clock")["id"]
    waiting = inbox.add("add a button")["id"]
    cancelled = inbox.add("never mind this one")["id"]
    inbox.close(done, "done", "Bigger.")
    inbox.mark_announced(done)
    inbox.close(unheard, "done", "Tidied.")
    inbox.close(asking, "needs-you", "Which colour?")
    inbox.mark_announced(asking)
    inbox.close(answered, "needs-you", "Where to?")
    inbox.mark_answered(answered)
    inbox.cancel(cancelled)

    clock[0] += ARCHIVE_S - 60
    assert inbox.archive_old() == 0

    clock[0] += 120
    inbox.reconcile()
    assert {r["id"] for r in inbox.all()} == {unheard, asking, waiting}
    for rid in (done, answered, cancelled):
        assert (inbox.root / "archive" / f"{rid}.json").is_file()
        assert inbox.get(rid)["id"] == rid  # still readable by id
    assert inbox.archive_old() == 0


def test_unknown_ids_are_still_none(tmp_path):
    inbox, _ = make(tmp_path)
    assert inbox.get("req-20260101-0000-abcd") is None
    assert inbox.get("../secrets") is None
