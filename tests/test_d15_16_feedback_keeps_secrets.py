"""D15-16: feedback goes to Tactwell's site, so a key, token or password pasted into it is blanked first."""
from __future__ import annotations

from basil import feedback, redact


def test_a_pasted_key_or_token_is_not_sent(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(redact, "_known", {"my-home-token-0123456789"})
    row = feedback.feedback_row("Claude says my key sk-ant-api03-" "abcdefghijklmnop is wrong, "
                                "and HA won't take my-home-token-0123456789 either")
    assert "sk-ant-api03" not in row["message"] and "my-home-token-0123456789" not in row["message"]
    assert row["message"].startswith("Claude says my key [redacted] is wrong")
