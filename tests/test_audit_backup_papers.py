"""Audit of Nov 30, R7: the nightly backup keeps the filed records and scans."""
from __future__ import annotations

from basil.app import BasilApp
from tests.conftest import FakeAnthropic


def test_filed_records_and_scans_are_in_the_nightly_backup(settings, clock) -> None:  # type: ignore[no-untyped-def]
    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    for path in ("records/candidacy/ethics.pdf", "scans/lease_1.jpg"):
        file = settings.data_dir / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(b"paper")
    basil.backups.run()
    day = settings.data_dir / "backups" / clock.now().date().isoformat()
    assert (day / "records" / "candidacy" / "ethics.pdf").read_bytes() == b"paper"
    assert (day / "scans" / "lease_1.jpg").read_bytes() == b"paper"
    basil.db.close()
