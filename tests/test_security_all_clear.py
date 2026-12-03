"""The security sweep says all clear only when every check ran."""
from __future__ import annotations

from basil.cos.securitywatch import clear_line, quiet_report


def test_an_unrun_check_is_named() -> None:
    ran = {"name": "The firewall", "status": "ok"}
    missed = {"name": "Microsoft Defender", "status": "unknown"}
    assert clear_line([ran]) == "All clear: 1 checks."
    assert "couldn't run: Microsoft Defender" in clear_line([ran, missed])
    report = quiet_report({"checks": [ran, missed], "findings": [], "resolved": []})
    assert "All clear" not in report and "Microsoft Defender" in report
