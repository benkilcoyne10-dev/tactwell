"""A screen reader hears a finished reply once, and hears nothing while it streams or when history loads."""

from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "hud" / "src"


def test_a_finished_reply_is_announced_and_history_is_not() -> None:
    src = (SRC / "components" / "ReplyNews.tsx").read_text(encoding="utf-8")
    assert 'aria-live="polite"' in src and "sr-only" in src
    assert "!m.streaming" in src  # never word by word
    assert "last.ts >= since" in src  # the history that loads in stays quiet


def test_the_announcer_is_mounted_whether_or_not_the_chat_is_on_screen() -> None:
    app = (SRC / "App.tsx").read_text(encoding="utf-8")
    assert "<ReplyNews messages={basil.messages} />" in app
    # outside the chat column, which is display:none on a phone's other tabs
    assert app.index("<ReplyNews") < app.index("<Console basil={basil}")
