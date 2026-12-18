"""The real instant router sends the warranty, content and expense phrases to their own answers."""
from __future__ import annotations

from tests.test_time_fast_path import _app


async def test_the_phrases_are_answered_without_the_model(settings, clock) -> None:  # type: ignore[no-untyped-def]
    app, claude = await _app(settings, clock)
    try:
        for text, part in [("the dryer warranty ends March 2028", "Warranty ends Mar 31, 2028"),
                           ("is the dryer still under warranty?", "under warranty until Mar 31, 2028"),
                           ("what should I post this week?", "Nothing's posted."),
                           ("Squarespace is a business expense", "counts as business"),
                           ("business expenses this month", "Gmail isn't connected"),
                           ("my coaching hours are Tuesdays 4 to 7", "Saved: coaching Tuesdays"),
                           ("what times can I offer?", "calendar isn't connected"),
                           ("build a 3 day program for Sam", "print to PDF"),
                           ("I bought the squat rack yesterday", "Got it. The squat rack"),
                           ("what gym equipment do I have?", "Gym equipment in the manual"),
                           ("bookmark Rogue squat rack https://www.roguefitness.com/rml-390f-monster-lite-rack",
                            "Bookmarked: Rogue squat rack"),
                           ("what links did I save about racks?", "roguefitness.com"),
                           ("player note for Jake: work on his left hand", "Noted for Jake"),
                           ("player notes for Jake", "work on his left hand")]:
            out = await app.instant.answer(text, person=True)
            assert out is not None and part in str(out), (text, out)
        assert claude.stream_calls == []
    finally:
        await app.stop()
