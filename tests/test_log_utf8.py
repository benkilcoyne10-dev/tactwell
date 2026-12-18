"""basil.log is read as UTF-8, so Basil writes it as UTF-8 whatever Windows' locale says."""
from __future__ import annotations

import io
import sys

from basil.__main__ import utf8_output


def test_a_cp1252_output_is_switched_to_utf8(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    raw = io.BytesIO()
    out = io.TextIOWrapper(raw, encoding="cp1252")
    monkeypatch.setattr(sys, "stdout", out)
    monkeypatch.setattr(sys, "stderr", None)  # pythonw: nothing to switch
    utf8_output()
    out.write("22\u00b0F")
    out.flush()
    assert raw.getvalue() == "22\u00b0F".encode("utf-8")
