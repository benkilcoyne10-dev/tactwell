"""/media needs no token, so it takes a plain clip name and nothing else (security review, SR3)."""
from __future__ import annotations

from pathlib import Path

import pytest

from basil.medialinks import sign

BAD = ["%5C%5Cevil-host%5Cshare%5Cx", "%5C%5C%3F%5CUNC%5Cevil-host%5Cs%5Cx", "%2F%2Fevil-host%2Fs%2Fx",
       "C%3A%5Cevil-host.txt", "..%5Cevil-host.db", ".evil-host"]


@pytest.mark.parametrize("name", BAD)
async def test_a_name_that_is_not_a_clip_never_reaches_the_disk(api, monkeypatch, name) -> None:  # type: ignore[no-untyped-def]
    seen: list[str] = []
    real = Path.resolve

    def spy(self: Path, *args: object, **kwargs: object) -> Path:
        if "evil-host" in str(self):
            seen.append(str(self))
            return self  # never let a failing run ask the network
        return real(self, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(Path, "resolve", spy)
    assert (await api.get(f"/media/{name}")).status == 404
    assert not seen


async def test_a_clip_name_is_still_served(api) -> None:  # type: ignore[no-untyped-def]
    media = api.basil.settings.data_dir / "media"
    media.mkdir(exist_ok=True)
    (media / "tts-1700000000-abc123.mp3").write_bytes(b"ID3")
    name = "tts-1700000000-abc123.mp3"
    assert (await api.get(f"/media/{name}?{sign(name)}")).status == 200
