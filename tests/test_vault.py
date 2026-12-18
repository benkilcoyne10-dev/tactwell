"""Secrets at rest: sign-in tokens sealed with DPAPI for this Windows user on this PC (basil/vault.py)."""
from __future__ import annotations

import base64
import json
import sys

import pytest

from basil import vault
from basil.integrations.google import GoogleWorkspace
from basil.push_actions import KEY as PUSH_KEY, ActionTokens

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="DPAPI is Windows-only; Basil's PC is Windows")

TOKEN = {"token": "ya29.access", "refresh_token": "1//refresh-secret", "client_id": "cid.apps.googleusercontent.com",
         "client_secret": "GOCSPX-secret", "token_uri": "https://oauth2.googleapis.com/token",
         "scopes": ["https://www.googleapis.com/auth/gmail.readonly"],
         "expiry": "2099-01-01T00:00:00Z"}  # unexpired: the test never reaches Google


def test_seal_and_open() -> None:
    sealed = vault.seal("a refresh token")
    assert sealed.startswith(vault.PREFIX) and "refresh" not in sealed
    assert vault.unseal(sealed) == "a refresh token"
    assert vault.seal("") == "" and vault.unseal("") == ""
    assert vault.unseal('{"plain": 1}') == '{"plain": 1}'  # written before sealing: read as it is
    with pytest.raises(vault.VaultError):  # damaged, or sealed somewhere else
        vault.unseal(vault.PREFIX + base64.b64encode(b"x" * 64).decode())
    with pytest.raises(vault.VaultError):
        vault.unseal(vault.PREFIX + "not base64!")


def test_googles_token_file_is_sealed_and_an_old_plain_one_gets_sealed(tmp_path) -> None:  # type: ignore[no-untyped-def]
    pytest.importorskip("google.auth", reason="optional Google libraries are not installed")
    path = tmp_path / "google_token.json"
    path.write_text(json.dumps(TOKEN), encoding="utf-8")  # the way it was written before sealing
    g = GoogleWorkspace(tmp_path / "creds.json", path)
    creds = g.credentials()
    assert creds.refresh_token == "1//refresh-secret" and creds.valid
    on_disk = path.read_text(encoding="utf-8")
    assert "refresh-secret" not in on_disk and "GOCSPX" not in on_disk  # sealed on the first read
    assert vault.is_sealed(json.loads(on_disk)["sealed"])
    assert GoogleWorkspace(tmp_path / "creds.json", path).credentials().refresh_token == "1//refresh-secret"
    # sealed on another PC (or for another user): as good as signed out, never a crash
    path.write_text(json.dumps({"sealed": vault.PREFIX + base64.b64encode(b"y" * 80).decode()}), encoding="utf-8")
    with pytest.raises(PermissionError):
        GoogleWorkspace(tmp_path / "creds.json", path).credentials()
    path.write_text('{"sealed": "half', encoding="utf-8")  # damaged: signed out too, so google-auth can run again
    with pytest.raises(PermissionError):
        GoogleWorkspace(tmp_path / "creds.json", path).credentials()


def test_notification_buttons_keep_only_a_hash(db) -> None:  # type: ignore[no-untyped-def]
    tokens = ActionTokens(db)
    token = tokens.mint("reminder_snooze", 7)
    assert token not in (db.get_setting(PUSH_KEY) or "")  # the database can't be used to tap a button
    assert tokens.use(token)["kind"] == "reminder_snooze" and tokens.use(token) is None  # still single use
    db.set_setting(PUSH_KEY, json.dumps({"old-raw-token": {"kind": "loop_close", "ref": "3", "exp": 9e12}}))
    assert tokens.use("old-raw-token")["kind"] == "loop_close"  # one minted before hashing still works, once
