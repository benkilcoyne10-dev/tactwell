"""Today's date in numbers, and free memory on this PC."""
import basil.cos.instant as instant
from tests.test_instant import make


async def test_date_numbers_and_memory(db, clock, monkeypatch):
    monkeypatch.setattr(instant, "system_status", lambda top: {"memory": {"total_gb": 16.0, "used_gb": 10.5}})
    inst, *_ = make(db, clock)
    assert "11/26/2026" in str(await inst.answer("what's today's date in numbers", person=True))
    assert "5.5 of 16 GB" in str(await inst.answer("how much memory is free", person=True))
    monkeypatch.setattr(instant, "system_status", lambda top: {})  # psutil missing: the model takes it
    assert await inst.answer("how much ram is available", person=True) is None
