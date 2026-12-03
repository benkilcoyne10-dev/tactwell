"""The scheduled morning briefing reaches the phone; a manual refresh doesn't."""
from __future__ import annotations


async def test_only_the_scheduled_briefing_is_pushed(settings, fake_client):
    from basil.app import BasilApp

    app = BasilApp(settings, client=fake_client, background=False)
    sent: list[tuple] = []

    async def fake_send(title, body, tag="basil", url="/"):
        sent.append((title, body, tag, url))
        return 1

    app.push.send = fake_send  # type: ignore[method-assign]
    app.bus.subscribe("briefing.ready", app._on_briefing)  # as start() does
    try:
        await app.briefing.run(speak=False)  # the HUD's "Refresh"
        assert sent == []
        await app.briefing.run(speak=False, scheduled=True)  # 7:30 on its own
        assert len(sent) == 1 and sent[0][0] == "Good morning" and sent[0][3] == "/?tab=Briefing"
        assert sent[0][1]  # the briefing's own words are the body
    finally:
        app.db.close()
