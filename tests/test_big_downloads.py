"""Big files over Tailscale (Nov 28: the tablet's 54 MB app download stopped at 1.1 MB): on Windows every file goes
out in plain chunks, because Tailscale's proxy aborted TransmitFile sends partway."""
from __future__ import annotations

import sys

import aiohttp.web_fileresponse as fileresponse


def test_files_skip_transmitfile_on_windows() -> None:
    import basil.server  # noqa: F401 - importing the server sets it

    if sys.platform == "win32":
        assert fileresponse.NOSENDFILE is True
