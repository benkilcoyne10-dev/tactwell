"""A network blip never drops a queued security upgrade."""
from __future__ import annotations

from basil.cos.depupgrades import UpgradeQueue, plan


async def test_a_failed_lookup_keeps_the_queued_job(db) -> None:  # type: ignore[no-untyped-def]
    queue = UpgradeQueue(db)
    queue.replace("PyPI", [{"id": "a-2", "ecosystem": "PyPI", "name": "a"},
                           {"id": "b-2", "ecosystem": "PyPI", "name": "b"}])

    async def post(url, body):  # type: ignore[no-untyped-def]
        raise OSError("offline")

    unread: set[str] = set()
    jobs = await plan(post, "PyPI", [("a", "1", ["X"])], unread)
    assert jobs == [] and unread == {"a"}
    assert [j["id"] for j in queue.replace("PyPI", jobs, unread)] == ["a-2"]  # b is no longer flagged: dropped
