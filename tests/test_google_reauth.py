"""A dead Google sign-in is replaced by signing in again, not a crash."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from basil.integrations.google import GoogleWorkspace

pytest.importorskip("google.oauth2.credentials")
pytest.importorskip("google_auth_oauthlib.flow")


def test_asking_to_write_with_a_read_only_sign_in_asks_google_again(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from google_auth_oauthlib.flow import InstalledAppFlow

    from basil import vault

    monkeypatch.setattr(vault, "available", lambda: False)
    token, client = tmp_path / "t.json", tmp_path / "c.json"
    saved = {"token": "made-up", "refresh_token": "made-up", "client_id": "made-up", "client_secret": "made-up",
             "expiry": "2099-01-01T00:00:00Z", "scopes": ["https://www.googleapis.com/auth/gmail.readonly"]}
    token.write_text(json.dumps(saved), encoding="utf-8")
    client.write_text("{}", encoding="utf-8")
    asked: list[str] = []

    class Fresh:
        valid = True

        def to_json(self) -> str:
            return json.dumps({**saved, "scopes": ["write"]})

    class Flow:
        def run_local_server(self, port: int = 0) -> Fresh:
            asked.append("google")
            return Fresh()

    monkeypatch.setattr(InstalledAppFlow, "from_client_secrets_file", staticmethod(lambda *a, **k: Flow()))
    google = GoogleWorkspace(client, token, write=True)
    google.credentials(interactive=True)
    assert asked == ["google"]


def test_a_revoked_token_leads_to_a_new_sign_in(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from google.auth.exceptions import RefreshError
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow

    from basil import vault

    monkeypatch.setattr(vault, "available", lambda: False)
    token, client = tmp_path / "t.json", tmp_path / "c.json"
    token.write_text(json.dumps({"token": "made-up", "refresh_token": "made-up", "client_id": "made-up",
                                 "client_secret": "made-up", "expiry": "2020-01-01T00:00:00Z"}), encoding="utf-8")
    client.write_text("{}", encoding="utf-8")

    def refuse(self, request):  # type: ignore[no-untyped-def]
        raise RefreshError("invalid_grant")

    class Fresh:
        valid = True

        def to_json(self) -> str:
            return "{}"

    class Flow:
        def run_local_server(self, port: int = 0) -> Fresh:
            return Fresh()

    monkeypatch.setattr(Credentials, "refresh", refuse)
    monkeypatch.setattr(InstalledAppFlow, "from_client_secrets_file", staticmethod(lambda *a, **k: Flow()))
    google = GoogleWorkspace(client, token)
    with pytest.raises(RefreshError):
        google.credentials()
    assert isinstance(google.credentials(interactive=True), Fresh)
