"""The morning push carries a Play button that streams the episode in Basil's own voice from the PC."""
from __future__ import annotations

from types import SimpleNamespace

from basil.push import push_payload


def test_payload_adds_play_action_only_for_a_local_path() -> None:
    p = push_payload("Good morning", "x" * 900, "basil-briefing", "/?tab=Briefing", "/?tab=Briefing&play=2026-11-27.wav")
    assert p["play_url"].endswith("play=2026-11-27.wav") and p["actions"][0]["action"] == "play"
    assert len(p["body"]) == 400
    plain = push_payload("Basil", "hi")
    assert "actions" not in plain and "play_url" not in plain
    evil = push_payload("Basil", "hi", url="https://evil.example", play_url="https://evil.example/a.wav")
    assert evil["url"] == "/" and "actions" not in evil


async def _app(settings, fake_client, audio: bytes | None):  # type: ignore[no-untyped-def]
    from basil.app import BasilApp
    from basil.voice.tts import Speech

    app = BasilApp(settings, client=fake_client, background=False)

    async def render(text):  # type: ignore[no-untyped-def]
        return Speech(text, text, audio, "audio/wav")

    app.tts = SimpleNamespace(render=render, name="kokoro")
    sent: list[dict] = []

    async def fake_send(title, body, tag="basil", url="/", play_url=""):  # type: ignore[no-untyped-def]
        sent.append({"title": title, "url": url, "play_url": play_url})
        return 1

    app.push.send = fake_send  # type: ignore[method-assign]
    return app, sent


async def test_scheduled_briefing_push_has_play_once_the_episode_exists(settings, fake_client) -> None:  # type: ignore[no-untyped-def]
    app, sent = await _app(settings, fake_client, b"RIFF....WAVEdata")
    try:
        await app._on_briefing(SimpleNamespace(data={"text": "Morning, the user. Snow after 3.", "scheduled": True}))
        eps = app.briefing_episodes()
        assert len(eps) == 1 and len(sent) == 1
        assert sent[0]["play_url"] == f"/?tab=Briefing&play={eps[0]['file']}"
        # a manual refresh saves the episode but never buzzes the phone
        await app._on_briefing(SimpleNamespace(data={"text": "Refreshed."}))
        assert len(sent) == 1 and len(app.briefing_episodes()) == 1
    finally:
        app.db.close()


async def test_no_voice_means_a_plain_push(settings, fake_client) -> None:  # type: ignore[no-untyped-def]
    app, sent = await _app(settings, fake_client, None)
    try:
        await app._on_briefing(SimpleNamespace(data={"text": "Morning.", "scheduled": True}))
        assert sent == [{"title": "Good morning", "url": "/?tab=Briefing", "play_url": ""}]
        assert app.briefing_episodes() == []
    finally:
        app.db.close()


async def test_episode_streams_with_range_requests(settings, fake_client) -> None:  # type: ignore[no-untyped-def]
    from aiohttp.test_utils import TestClient, TestServer

    from basil.server import create_app

    app, _ = await _app(settings, fake_client, b"RIFF" + b"\0" * 4000)
    await app._on_briefing(SimpleNamespace(data={"text": "Morning."}))
    client = TestClient(TestServer(create_app(app)))
    await client.start_server()
    try:
        name = app.briefing_episodes()[0]["file"]
        resp = await client.get(f"/api/briefing/episodes/{name}", headers={"Range": "bytes=0-99"})
        assert resp.status == 206 and len(await resp.read()) == 100  # the phone starts before the whole file
        assert (await client.get("/api/briefing/episodes/..%2F.env")).status == 404
    finally:
        await client.close()
        app.db.close()
