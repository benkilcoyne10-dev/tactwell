"""Frigate being down when Basil starts doesn't leave the camera list empty until a restart."""
import asyncio

from basil.events import EventBus
from basil.hal import frigate


class Reply:
    def __init__(self, up):
        self.up = up

    async def __aenter__(self):
        if not self.up:
            raise OSError("refused")
        return self

    async def __aexit__(self, *a):
        return False

    def raise_for_status(self):
        pass

    async def json(self):
        return {"cameras": {"porch": {}}}


class Session:
    closed = False
    up = False
    calls = 0

    def get(self, url, **kw):
        self.calls += 1
        return Reply(self.up)


def test_the_list_is_read_again_once_frigate_is_back(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(frigate.time, "monotonic", lambda: now[0])
    session = Session()
    cams = frigate.FrigateCameras(EventBus(), frigate_url="http://frigate", session=session)

    async def run():
        await cams.start()
        session.up = True
        assert await cams.list_cameras() == [] and session.calls == 1  # not hammered
        now[0] += frigate.RETRY_S
        assert [c["id"] for c in await cams.list_cameras()] == ["porch"]
        await cams.list_cameras()
        assert session.calls == 2  # a good list is kept

    asyncio.run(run())
