"""The Intel Mac package leaves out cryptography. Its update check never gets as far as a signature, and an update
staged anyway (a data folder brought over from a Windows PC) is refused in one line, never applied."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from basil import updates


@pytest.fixture
def no_crypto(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in [m for m in sys.modules if m == "cryptography" or m.startswith("cryptography.")] + ["cryptography"]:
        monkeypatch.setitem(sys.modules, name, None)  # every import of it now fails, as on that Mac


async def test_a_mac_update_check_never_imports_cryptography(tmp_path: Path, no_crypto: None) -> None:
    assert not updates.one_click(tmp_path)  # the Mac app folder has no runtime/ and no MANIFEST.sha256
    st = await updates.Updater(root=tmp_path).check(force=True)  # an import of cryptography would raise here
    assert not st["one_click"] and st["error"] is None and st["ready"] is None


def test_a_staged_update_without_cryptography_is_refused_in_one_line(tmp_path: Path, no_crypto: None) -> None:
    folder = tmp_path / "data" / "updates"
    folder.mkdir(parents=True)
    (folder / "ready.json").write_text(json.dumps({"version": "9.9.0", "zip": "9.9.0.zip"}), encoding="utf-8")
    (folder / "update.json").write_bytes(b'{"version": "9.9.0"}')
    (folder / "update.json.sig").write_bytes(b"x" * 64)
    (folder / "9.9.0.zip").write_bytes(b"zip")
    assert updates.verify_ready(tmp_path) == (False, "can't verify the update: the cryptography package is missing")
    with pytest.raises(updates.UpdateError, match="cryptography package is missing"):
        updates.read_signed(b"{}", b"x" * 64)
