"""Offline, "what's playing" and "local events" answer from the last saved reading, with its time."""

import json

from basil.app import BasilApp


async def test_offline_says_the_last_reading(settings, fake_client) -> None:  # type: ignore[no-untyped-def]
    app = BasilApp(settings, client=fake_client, background=False)
    try:
        app.netwatch.offline = lambda: True  # type: ignore[method-assign]
        assert await app.netwatch.offline_instant("local events", True) is None  # nothing saved: as before
        app.db.set_setting("eventsradar.last", json.dumps({"at": "2026-12-11T09:00:00", "say": "Fun run Saturday."}))
        app.db.set_setting("spotify.last_line", json.dumps({"at": 1765500000, "line": "Playing something."}))
        said = await app.netwatch.offline_instant("local events", True)
        assert said == ("I'm offline. As of Dec 11: Fun run Saturday.", "offline")
        song = await app.netwatch.offline_instant("what's playing", True)
        assert song and song[0].startswith("I'm offline. Last I looked, ") and song[0].endswith("Playing something.")
    finally:
        app.db.close()
