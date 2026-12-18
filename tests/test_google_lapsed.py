"""A lapsed Google sign-in shows on Today by itself, and clears after the next call that works."""

import asyncio
from datetime import datetime

import pytest

from basil.integrations.google import GoogleWorkspace


class RefreshError(Exception):
    """Stands in for google.auth.exceptions.RefreshError."""


def boom(exc):
    def fn():
        raise exc
    return fn


@pytest.mark.parametrize("exc", [RefreshError("invalid_grant"),
                                 PermissionError("Google isn't authorised yet. Run: python -m basil google-auth")])
def test_a_refused_sign_in_is_said_then_cleared(tmp_path, exc) -> None:
    google = GoogleWorkspace(tmp_path / "c.json", tmp_path / "t.json")
    now = datetime(2026, 12, 9, 22, 0)
    assert google.lapsed_heads_up(now) == []
    with pytest.raises(type(exc)):
        asyncio.run(google._call(boom(exc)))
    [item] = google.lapsed_heads_up(now)
    assert "google-auth" in item["text"]
    asyncio.run(google._call(lambda: []))
    assert google.lapsed_heads_up(now) == []


@pytest.mark.parametrize("exc", [PermissionError("no write access"), ValueError("bad request")])
def test_other_errors_are_not_a_lapsed_sign_in(tmp_path, exc) -> None:
    google = GoogleWorkspace(tmp_path / "c.json", tmp_path / "t.json")
    with pytest.raises(type(exc)):
        asyncio.run(google._call(boom(exc)))
    assert google.lapsed is False
