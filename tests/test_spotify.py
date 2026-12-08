"""Spotify for Basil: PKCE sign-in, token refresh, play / pause / skip on the user's devices, instant voice, safety."""
from __future__ import annotations

import json
from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest

from basil import vault
from basil.integrations.spotify import (ACCOUNT_KEY, CLIENT_KEY, TOKENS_KEY, Spotify, SpotifyError, pkce_pair,
                                        register_spotify_tools)
from basil.skills.registry import ToolContext, ToolRegistry

CID = "0123456789abcdef0123456789abcdef"
REDIRECT = "http://127.0.0.1:8765/oauth/spotify/callback"
PIXEL = {"id": "dev-pixel", "name": "Pixel 10", "type": "Smartphone", "is_active": False, "volume_percent": 60}
PC = {"id": "dev-pc", "name": "TOWERPC", "type": "Computer", "is_active": False, "volume_percent": 30}
TRACK = {"uri": "spotify:track:1", "name": "Till I Collapse", "artists": [{"name": "Eminem"}, {"name": "Nate Dogg"}],
         "album": {"name": "The Eminem Show", "images": [{"url": "https://i.scdn.co/big"}, {"url": "https://i.scdn.co/mid"},
                                                         {"url": "https://i.scdn.co/small"}]}, "duration_ms": 297000}


class FakeHttp:
    """Spotify's accounts and Web API, in memory."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, Any, Any, Any]] = []
        self.devices = [PIXEL, PC]
        self.player: dict[str, Any] | None = None
        self.premium = True
        self.refresh_ok = True
        self.sticks = True  # a play or a move that Spotify takes starts playing there (see NotPlayingHttp)

    async def __call__(self, method, url, headers, params, form, body):  # type: ignore[no-untyped-def]
        status, data = await self._answer(method, url, headers, params, form, body)
        path = url.split("/v1", 1)[-1]
        if self.sticks and method == "PUT" and path in ("/me/player/play", "/me/player") and status == 204:
            dev_id = (params or {}).get("device_id") or ((body or {}).get("device_ids") or [None])[0]
            dev = next((d for d in self.devices if d["id"] == dev_id), None) or next(
                (d for d in self.devices if d.get("is_active")), None)
            if dev is not None:
                self.player = {**(self.player or {}), "is_playing": True, "device": {**dev, "is_active": True}}
        return status, data

    async def _answer(self, method: str, url: str, headers: dict[str, str], params: Any, form: Any, body: Any):  # type: ignore[no-untyped-def]
        self.calls.append((method, url, params, form, body))
        if url.endswith("/api/token"):
            if form["grant_type"] == "authorization_code":
                assert form["code_verifier"] and form["client_id"] == CID and form["redirect_uri"] == REDIRECT
                return 200, {"access_token": "acc-1", "refresh_token": "ref-1", "expires_in": 3600}
            if not self.refresh_ok:
                return 400, {"error": "invalid_grant"}
            return 200, {"access_token": "acc-2", "expires_in": 3600}
        path = url.split("/v1", 1)[1]
        if path == "/me":
            return 200, {"id": "owner", "display_name": "The user", "product": "premium" if self.premium else "free"}
        if path == "/me/player/devices":
            return 200, {"devices": self.devices}
        if path == "/me/player" and method == "GET":
            return (200, self.player) if self.player else (204, None)
        if path == "/me/player/recently-played":
            return 200, getattr(self, "recent", {"items": []})
        if path == "/me/playlists":
            return 200, {"items": [{"name": "Lifting", "uri": "spotify:playlist:lift"}, {"name": "Focus", "uri": "spotify:playlist:focus"}]}
        if path == "/search":
            return 200, {"tracks": {"items": [TRACK]}, "artists": {"items": [{"name": "Eminem", "uri": "spotify:artist:em"}]},
                         "playlists": {"items": [{"name": "Beast Mode", "uri": "spotify:playlist:beast"}]}}
        if not self.premium and method in ("PUT", "POST"):
            return 403, {"error": {"status": 403, "message": "Player command failed: Premium required", "reason": "PREMIUM_REQUIRED"}}
        if path == "/me/player/volume" and (self.player or {}).get("device"):
            self.player["device"]["volume_percent"] = int(params["volume_percent"])  # type: ignore[index]
        playing_on = ((self.player or {}).get("device") or {}).get("id") if (self.player or {}).get("is_playing") else None
        if path == "/me/player/play" and not body and playing_on and (params or {}).get("device_id") in (None, playing_on):
            # resuming what's already playing there (another device is a move, which Spotify takes)
            return 403, {"error": {"status": 403, "message": "Player command failed: Restriction violated", "reason": "UNKNOWN"}}
        if path == "/me/player/play" and not (params or {}).get("device_id") and not any(d["is_active"] for d in self.devices):
            return 404, {"error": {"status": 404, "message": "Player command failed: No active device found", "reason": "NO_ACTIVE_DEVICE"}}
        return 204, None


@pytest.fixture
def sp(db):  # type: ignore[no-untyped-def]
    http = FakeHttp()
    s = Spotify(db, http=http)
    s.open_desktop = None  # never the real Spotify app from a test
    s.http = http  # type: ignore[attr-defined]
    return s


async def connect(s: Spotify) -> None:
    s.set_client_id(CID)
    url = s.login_url(REDIRECT)
    state = parse_qs(urlparse(url).query)["state"][0]
    await s.finish_login("the-code", state)


def test_pkce_pair_is_s256() -> None:
    import base64
    import hashlib

    verifier, challenge = pkce_pair()
    assert 43 <= len(verifier) <= 128
    assert challenge == base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")


async def test_sign_in_only_with_basils_own_state(sp, db) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(SpotifyError):
        sp.set_client_id("not-a-client-id")
    with pytest.raises(SpotifyError):
        sp.login_url(REDIRECT)  # no client ID yet
    sp.set_client_id(CID)
    url = sp.login_url(REDIRECT)
    q = parse_qs(urlparse(url).query)
    assert q["client_id"] == [CID] and q["code_challenge_method"] == ["S256"] and q["redirect_uri"] == [REDIRECT]
    assert "user-modify-playback-state" in q["scope"][0] and "client_secret" not in url
    with pytest.raises(SpotifyError):
        await sp.finish_login("code", "a-state-basil-never-made")
    account = await sp.finish_login("code", q["state"][0])
    assert account["name"] == "The user" and sp.connected
    with pytest.raises(SpotifyError):
        await sp.finish_login("code", q["state"][0])  # single use
    raw = db.get_setting(TOKENS_KEY)
    assert not vault.available() or (vault.is_sealed(raw) and "ref-1" not in raw)  # sealed at rest: a copied database or backup leaks nothing
    assert json.loads(vault.unseal(raw))["refresh"] == "ref-1"


async def test_an_old_state_is_refused(db) -> None:  # type: ignore[no-untyped-def]
    now = [1000.0]
    s = Spotify(db, http=FakeHttp(), time_fn=lambda: now[0])
    s.set_client_id(CID)
    state = parse_qs(urlparse(s.login_url(REDIRECT)).query)["state"][0]
    now[0] += 601
    with pytest.raises(SpotifyError):
        await s.finish_login("code", state)


def tokens(db) -> dict:  # type: ignore[no-untyped-def]
    return json.loads(vault.unseal(db.get_setting(TOKENS_KEY)))


async def test_tokens_refresh_and_a_revoked_sign_in_disconnects(sp, db) -> None:  # type: ignore[no-untyped-def]
    await connect(sp)
    tok = tokens(db)
    tok["expires_at"] = 0
    db.set_setting(TOKENS_KEY, json.dumps(tok))  # written before sealing: still read, and sealed on the way
    await sp.devices()
    assert not vault.available() or vault.is_sealed(db.get_setting(TOKENS_KEY))
    assert tokens(db)["access"] == "acc-2"
    assert tokens(db)["refresh"] == "ref-1"  # kept when Spotify doesn't send a new one
    tok = tokens(db)
    tok["expires_at"] = 0
    db.set_setting(TOKENS_KEY, vault.seal(json.dumps(tok)))
    sp.http.refresh_ok = False
    with pytest.raises(SpotifyError, match="signed Basil out"):
        await sp.devices()
    assert not sp.connected


async def test_play_finds_his_playlist_and_wakes_the_phone(sp) -> None:  # type: ignore[no-untyped-def]
    await connect(sp)
    said = await sp.play("my lifting playlist")
    assert said == "Playing your Lifting playlist on Pixel 10."  # no active device: his phone, which plays through the main speaker
    put = [c for c in sp.http.calls if c[1].endswith("/me/player/play")][-1]
    assert put[2] == {"device_id": "dev-pixel"} and put[4] == {"context_uri": "spotify:playlist:lift"}
    assert await sp.play("till i collapse by eminem", "the pc") == "Playing “Till I Collapse” by Eminem and Nate Dogg on TOWERPC."
    assert await sp.play("eminem") == "Playing Eminem on Pixel 10."
    assert (await sp.play("music", "the desk speaker")).endswith("on Pixel 10.")  # the speaker hangs off the phone
    assert "I don't see the tablet" in await sp.play("", "the tablet")


async def test_liked_songs_plays_his_library_not_a_search_result(sp) -> None:  # type: ignore[no-untyped-def]
    await connect(sp)
    said = await sp.instant("play my liked songs on spotify", True)
    assert said == ("Playing your liked songs on Pixel 10.", "spotify_play")
    put = [c for c in sp.http.calls if c[1].endswith("/me/player/play")][-1]
    assert put[4] == {"context_uri": "spotify:user:owner:collection"}
    assert not [c for c in sp.http.calls if c[1].endswith("/search")]


def waking(http: FakeHttp, after: int, player: dict[str, Any] | None = None):  # type: ignore[no-untyped-def]
    """A clock and a sleep for the waiting request: the phone's Spotify wakes (the user opens it) after ``after`` looks."""
    now = [1000.0]
    looks: list[float] = []

    async def sleep(s: float) -> None:
        now[0] += s
        looks.append(s)
        if len(looks) == after:
            http.devices = [PC, PIXEL]
            http.player = player

    return (lambda: now[0]), sleep, looks


async def test_an_asleep_phone_gets_the_music_when_spotify_wakes(db) -> None:  # type: ignore[no-untyped-def]
    http = FakeHttp()
    clock, sleep, looks = waking(http, after=2)
    sp = Spotify(db, http=http, time_fn=clock, sleep_fn=sleep)
    await connect(sp)
    http.devices = [PC]  # the phone's Spotify went idle and dropped off Spotify's list
    said = await sp.play("my lifting playlist", "the desk speaker")
    assert said == "Spotify's asleep on your Pixel. Open Spotify on your phone and I'll start your Lifting playlist on the desk speaker."
    assert not [c for c in http.calls if c[0] == "PUT"]  # nothing went to the PC instead
    await sp._waiter  # type: ignore[misc]
    put = [c for c in http.calls if c[0] == "PUT"][-1]
    assert put[1].endswith("/me/player/play") and put[2] == {"device_id": "dev-pixel"} and put[4] == {"context_uri": "spotify:playlist:lift"}
    assert len(looks) == 2


async def test_the_waiting_request_lets_his_own_choice_stand(db) -> None:  # type: ignore[no-untyped-def]
    http = FakeHttp()
    playing = {"is_playing": True, "item": TRACK, "device": {"id": "dev-pixel", "name": "Pixel 10"}}
    clock, sleep, _ = waking(http, after=1, player=playing)
    sp = Spotify(db, http=http, time_fn=clock, sleep_fn=sleep)
    await connect(sp)
    http.devices = [PC]
    said = await sp.transfer("my phone")
    assert said == "Spotify's asleep on your Pixel. Open Spotify on your phone and I'll move the music there."
    await sp._waiter  # type: ignore[misc]
    assert not [c for c in http.calls if c[0] == "PUT"]  # he pressed play on the phone himself first


async def test_a_phone_that_never_wakes_lets_the_request_lapse(db) -> None:  # type: ignore[no-untyped-def]
    http = FakeHttp()
    clock, sleep, looks = waking(http, after=10_000)
    sp = Spotify(db, http=http, time_fn=clock, sleep_fn=sleep)
    await connect(sp)
    http.devices = [PC]
    said = await sp.play("", "the truck")
    assert said == "Spotify's asleep on your Pixel. Open Spotify on your phone and I'll start the music in the truck."
    await sp._waiter  # type: ignore[misc]
    assert len(looks) == 40 and not [c for c in http.calls if c[0] == "PUT"]  # two minutes, then quietly let go


async def test_the_desk_speaker_on_the_pc_means_the_pcs_spotify(sp) -> None:  # type: ignore[no-untyped-def]
    await connect(sp)
    sp.speaker_fn = lambda: {"name": "desk speaker D12"}  # the speaker hangs off the PC's Bluetooth now
    assert await sp.play("my lifting playlist", "the desk speaker") == "Playing your Lifting playlist on the desk speaker."
    put = [c for c in sp.http.calls if c[1].endswith("/me/player/play")][-1]
    assert put[2] == {"device_id": "dev-pc"}
    assert await sp.play("eminem") == "Playing Eminem on the desk speaker."  # no words, nothing playing: the PC and its speaker
    assert (await sp.play("eminem", "my phone")).endswith("on Pixel 10.")  # the phone when he says so
    assert await sp.transfer("the speaker") == "Moved the music to the desk speaker."
    sp.speaker_fn = lambda: None  # the main speaker back on the phone
    assert (await sp.play("music", "the desk speaker")).endswith("on Pixel 10.")


async def test_basil_opens_spotify_on_the_pc_when_it_isnt_running(db) -> None:  # type: ignore[no-untyped-def]
    http = FakeHttp()

    async def sleep(_: float) -> None:
        return None

    sp = Spotify(db, http=http, sleep_fn=sleep)
    await connect(sp)
    sp.speaker_fn = lambda: {"name": "desk speaker D12"}
    http.devices = [PIXEL]  # Spotify is closed on the PC
    opened: list[int] = []

    def open_app() -> None:
        opened.append(1)
        http.devices = [PIXEL, PC]  # it starts and shows up on Spotify

    sp.open_desktop = open_app
    assert await sp.play("music", "the desk speaker") == "Playing on the desk speaker."
    assert opened == [1] and [c for c in http.calls if c[1].endswith("/me/player/play")][-1][2] == {"device_id": "dev-pc"}
    http.devices = [PIXEL]
    sp.open_desktop = lambda: None  # it never comes up: said plainly, and nothing plays on the phone instead
    puts = len([c for c in http.calls if c[0] == "PUT"])
    assert await sp.play("music", "the desk speaker") == "Spotify didn't come up on this PC. Open it once and ask me again."
    assert len([c for c in http.calls if c[0] == "PUT"]) == puts


@pytest.mark.parametrize("listed,ask", [([], "play"), ([PC], "play"), ([PC], "transfer")])
async def test_a_closed_pc_spotify_is_opened_and_tried_again(db, listed, ask) -> None:  # type: ignore[no-untyped-def]
    """Open nowhere, or closed but still on Spotify's list (it refuses with "no active device"): it gets opened."""
    http = FakeHttp()
    up: list[int] = []

    async def app_closed(method: str, url: str, headers: Any, params: Any, form: Any, body: Any):  # type: ignore[no-untyped-def]
        if method == "PUT" and not up:
            return 404, {"error": {"status": 404, "message": "Device not found", "reason": "NO_ACTIVE_DEVICE"}}
        return await http(method, url, headers, params, form, body)

    async def sleep(_: float) -> None:
        return None

    def open_app() -> None:
        up.append(1)
        http.devices = [PC]

    sp = Spotify(db, http=app_closed, sleep_fn=sleep)
    await connect(sp)
    sp.speaker_fn = lambda: {"name": "EDIFIER D12"} if listed else None
    sp.open_desktop = open_app
    http.devices = list(listed)
    said = await (sp.transfer("the pc") if ask == "transfer" else sp.play())
    assert up == [1] and said.startswith("Moved" if ask == "transfer" else "Playing")
    assert [c for c in http.calls if c[0] == "PUT"]


def ducking(db, device: dict[str, Any]):  # type: ignore[no-untyped-def]
    """Spotify with a fake clock, playing on ``device``."""
    http = FakeHttp()
    now = [1000.0]

    async def sleep(s: float) -> None:
        now[0] += s

    sp = Spotify(db, http=http, time_fn=lambda: now[0], sleep_fn=sleep)
    sp.open_desktop = None
    http.player = {"is_playing": True, "item": TRACK, "device": device}
    return sp, http


def volumes(http: FakeHttp) -> list[int]:
    return [c[2]["volume_percent"] for c in http.calls if c[1].endswith("/me/player/volume")]


PC_PLAYING = {"id": "dev-pc", "name": "TOWERPC", "type": "Computer", "volume_percent": 80}


async def test_music_on_the_pc_goes_down_while_basil_talks_then_comes_back(db) -> None:  # type: ignore[no-untyped-def]
    sp, http = ducking(db, dict(PC_PLAYING))
    await connect(sp)
    await sp.prepare()
    await sp.duck(3.0)
    assert volumes(http) == [24]  # about a third, before he starts
    await sp.duck(2.0)  # the next clip while he's still talking: no second dip
    await sp._unducker  # type: ignore[misc]
    assert volumes(http) == [24, 80] and http.player["device"]["volume_percent"] == 80  # type: ignore[index]


async def test_his_own_volume_during_the_dip_stands(db) -> None:  # type: ignore[no-untyped-def]
    sp, http = ducking(db, dict(PC_PLAYING))
    await connect(sp)
    await sp.prepare()
    await sp.duck(3.0)
    assert await sp.control("volume", 50) == "Music volume 50%."  # "Basil, music volume 50"
    await sp._unducker  # type: ignore[misc]
    assert volumes(http) == [24, 50]
    sp2, http2 = ducking(db, dict(PC_PLAYING))
    await sp2.prepare()
    await sp2.duck(3.0)
    http2.player["device"]["volume_percent"] = 60  # type: ignore[index]  # he turned it up in Spotify itself
    await sp2._unducker  # type: ignore[misc]
    assert volumes(http2) == [24]  # nothing brought back over his 60


async def test_the_desk_speaker_reconnecting_is_still_the_pcs_never_the_phone(db) -> None:  # type: ignore[no-untyped-def]
    """The user carried the main speaker to the kitchen and it was off the PC's Bluetooth for 100 s; "put music
    back on edifer" moved Spotify to his Pixel. While it was on the PC a few minutes ago, it's still the PC's."""
    sp, http = ducking(db, dict(PC_PLAYING))
    await connect(sp)
    http.devices = [PIXEL, PC]
    sp.speaker_fn = lambda: None  # off the PC's Bluetooth right now...
    sp.recent_speaker_fn = lambda: "desk speaker D12"  # ...but it was there a minute ago
    assert sp._wanted("the edifer") == "Computer" and sp._wanted("the speaker") == "Computer"
    reply = await sp.transfer("the desk speaker")
    moved = [c for c in http.calls if c[0] == "PUT" and c[1].endswith("/me/player")][-1]
    assert moved[4]["device_ids"] == ["dev-pc"]  # the PC, not the Pixel
    assert reply == "Moved the music to the PC, and the desk speaker as soon as it's back on the PC's Bluetooth."
    sp.recent_speaker_fn = lambda: ""  # gone long enough: it may be on the phone again
    assert sp._wanted("the desk speaker") == "Smartphone"


def test_bluetooth_remembers_the_speaker_for_a_few_minutes() -> None:
    from basil.bluetooth import Bluetooth

    now = [1000.0]
    bt = Bluetooth(platform="win32", time_fn=lambda: now[0])
    bt.snap = {"radio": "on", "devices": [{"name": "desk speaker D12", "connected": True, "kind": "audio"}],
               "audio": [], "default_out": "Speakers (desk speaker D12)"}
    assert bt.recent_speaker() == "desk speaker D12"
    bt.snap = {"radio": "on", "devices": [{"name": "desk speaker D12", "connected": False, "kind": "audio"}],
               "audio": [], "default_out": "Speakers (Senary Audio)"}
    now[0] += 100  # carried to the kitchen
    assert bt.speaker() is None and bt.recent_speaker() == "desk speaker D12"
    now[0] += 600
    assert bt.recent_speaker() == ""


async def test_while_basil_listens_the_music_goes_lower_still(db) -> None:  # type: ignore[no-untyped-def]
    """A song 5 dB under the user's voice garbled 28% of his words even with Parakeet. While Basil listens (the
    question after "hey basil", the user's answer) the music drops to a tenth, then comes back to where it was."""
    sp, http = ducking(db, dict(PC_PLAYING))
    await connect(sp)
    await sp.prepare()
    await sp.listen(3.0)
    await sp._unducker  # type: ignore[misc]
    assert volumes(http) == [8, 80]  # a tenth of his 80, then his 80 again
    sp2, http2 = ducking(db, dict(PC_PLAYING))
    await sp2.prepare()
    await sp2.duck(3.0)  # Basil answering: a third
    await sp2.listen(3.0)  # he asked something and listens: lower still
    await sp2.duck(2.0)  # talking again mid-conversation: it doesn't bounce back up
    await sp2._unducker  # type: ignore[misc]
    assert volumes(http2) == [24, 8, 80]


async def test_a_dip_that_starts_as_the_last_one_ends_keeps_his_volume(db) -> None:  # type: ignore[no-untyped-def]
    """A dip began just as the one before was coming back up, read the music at that dip's level, saved
    it as the user's volume, and later "brought it back" to 5 of his 61."""
    import copy

    sp, http = ducking(db, dict(PC_PLAYING))
    await connect(sp)
    await sp.prepare()
    await sp.listen(3.0)  # a tenth of his 80
    sp._unducker.cancel()  # type: ignore[union-attr]  # that dip is ending...
    sp._ducked = None  # ...and has let go
    http.player["device"]["volume_percent"] = 8  # type: ignore[index]  # the music still at its level
    sp._player = (sp._time(), copy.deepcopy(http.player))  # and that's what was last read
    await sp.duck(3.0)  # Basil starts talking right then
    await sp._unducker  # type: ignore[misc]
    assert volumes(http) == [8, 24, 80]  # a third of HIS 80, then his 80 again


async def test_music_on_the_phone_or_nothing_playing_is_left_alone(db) -> None:  # type: ignore[no-untyped-def]
    sp, http = ducking(db, {"id": "dev-pixel", "name": "Pixel 10", "type": "Smartphone", "volume_percent": 80})
    await connect(sp)
    await sp.prepare()
    await sp.duck(3.0)  # Android lowers Spotify for Basil's voice on its own
    http.player = None
    sp._player = (0.0, None)
    await sp.prepare()
    await sp.duck(3.0)
    assert volumes(http) == [] and sp._unducker is None


async def test_the_now_playing_tile_gets_one_cached_look(sp) -> None:  # type: ignore[no-untyped-def]
    assert await sp.now() == {"connected": False, "now": None}
    await connect(sp)
    sp.http.player = {"is_playing": True, "progress_ms": 1000, "item": TRACK,
                      "device": {"id": "dev-pc", "name": "TOWERPC", "type": "Computer", "volume_percent": 40}}
    sp.speaker_fn = lambda: {"name": "desk speaker D12"}
    out = await sp.now()
    now = out["now"]
    assert now["title"] == "Till I Collapse" and now["artist"] == "Eminem and Nate Dogg" and now["where"] == "the desk speaker"
    assert now["art"] == "https://i.scdn.co/mid" and now["playing"] and now["duration_ms"] == 297000
    looks = len([c for c in sp.http.calls if c[1].endswith("/me/player")])
    await sp.now()  # a second HUD within 8 seconds: the cache, not Spotify
    assert len([c for c in sp.http.calls if c[1].endswith("/me/player")]) == looks
    assert not [c for c in sp.http.calls if c[1].endswith("/me/player/devices")]  # no device list for the tile
    sp.http.player = None
    sp._player = (0.0, None)
    assert (await sp.now())["now"] is None  # nothing playing: the tile stays off Today


async def test_the_welcome_home_song_and_never_over_his_music(sp) -> None:  # type: ignore[no-untyped-def]
    import time as _t
    from datetime import datetime as _dt, timezone as _tz

    await connect(sp)
    iso = lambda ago: _dt.fromtimestamp(_t.time() - ago, _tz.utc).isoformat().replace("+00:00", "Z")  # noqa: E731
    other = {**TRACK, "uri": "spotify:track:2", "name": "711", "artists": [{"name": "Toby"}]}
    sp.http.recent = {"items": [{"track": other, "played_at": iso(600)}, {"track": TRACK, "played_at": iso(3600)},
                                {"track": TRACK, "played_at": iso(7200)}, {"track": other, "played_at": iso(3 * 86400)}]}
    song = await sp.song_of_the_day()
    assert song == {"title": "Till I Collapse", "artist": "Eminem and Nate Dogg", "uri": "spotify:track:1"}  # most plays today
    sp.http.player = {"is_playing": True, "item": TRACK, "device": {"id": "dev-pixel", "name": "Pixel 10", "type": "Smartphone"}}
    assert await sp.play_on_pc("spotify:track:1") is False  # his phone is playing: left alone
    sp.http.player = None
    assert await sp.play_on_pc("spotify:track:1", volume=40) is True
    puts = [c for c in sp.http.calls if c[0] == "PUT"]
    assert puts[-2][2] == {"volume_percent": 40, "device_id": "dev-pc"}
    assert puts[-1][2] == {"device_id": "dev-pc"} and puts[-1][4] == {"uris": ["spotify:track:1"]}


async def test_a_name_word_like_the_never_picks_a_device(sp) -> None:  # type: ignore[no-untyped-def]
    await connect(sp)
    sp.http.devices = [{"id": "dev-tv", "name": "Theater Room", "type": "TV", "is_active": False, "volume_percent": 20}, PC]
    assert (await sp.play("eminem", "the pc")).endswith("on TOWERPC.")
    assert sp._PLAY.match("play music on the desk speaker speaker").group("dev") == "the desk speaker speaker"
    assert sp._PLAY.match("play my lifting playlist through the desk speaker").group("q") == "my lifting playlist"
    assert sp._PLAY.match("play songs in the key of life").group("dev") is None


async def test_play_music_on_what_is_already_playing_just_says_so(sp) -> None:  # type: ignore[no-untyped-def]
    await connect(sp)
    sp.http.devices = [{**PIXEL, "is_active": True}, PC]
    sp.http.player = {"is_playing": True, "item": TRACK, "device": {"id": "dev-pixel", "name": "Pixel 10"}}
    assert await sp.play("music", "the desk speaker") == "Already playing on Pixel 10."
    assert await sp.play("") == "Already playing on Pixel 10."
    assert await sp.control("resume") == "Already playing."
    assert not [c for c in sp.http.calls if c[0] == "PUT"]  # nothing sent: Spotify refuses a resume of what's playing
    assert (await sp.play("music", "the pc")).endswith("on TOWERPC.")  # another device: the music moves there
    sp.http.player = {"is_playing": True, "item": TRACK, "device": {"id": "dev-pc", "name": "TOWERPC"}}
    with pytest.raises(SpotifyError, match="wouldn't do that"):
        await sp._api("PUT", "/me/player/play")


async def test_a_control_that_works_shows_premium(sp, db) -> None:  # type: ignore[no-untyped-def]
    await connect(sp)
    db.set_setting(ACCOUNT_KEY, json.dumps({"name": "The user", "product": "", "id": "owner"}))  # /me without the plan's scope
    assert sp.systems_line()["value"] == "connected"
    await sp.devices()  # reading never says anything about the plan
    assert sp.account()["product"] == ""
    await sp.control("pause")
    assert sp.account()["product"] == "premium" and sp.systems_line()["value"] == "connected · Premium"


async def test_premium_and_no_device_are_said_plainly(sp) -> None:  # type: ignore[no-untyped-def]
    await connect(sp)
    sp.http.devices = []
    assert "Open it on your phone once" in await sp.play("eminem")
    sp.http.devices = [PIXEL]
    sp.http.premium = False
    with pytest.raises(SpotifyError, match="Premium"):
        await sp.control("pause")


async def test_now_playing_and_status_never_show_tokens(sp) -> None:  # type: ignore[no-untyped-def]
    await connect(sp)
    sp.http.player = {"is_playing": True, "item": TRACK, "progress_ms": 1000, "device": {"name": "Pixel 10", "volume_percent": 60}}
    assert await sp.now_line() == "Playing “Till I Collapse” by Eminem and Nate Dogg on Pixel 10."
    st = await sp.status()
    assert st["now"]["art"] == "https://i.scdn.co/mid" and st["now"]["device"] == "Pixel 10"
    text = json.dumps(st)
    assert "acc-" not in text and "ref-" not in text and "verifier" not in text
    assert sp.systems_line() == {"key": "spotify", "label": "Spotify", "value": "connected · Premium", "ok": True}


async def test_instant_music(sp) -> None:  # type: ignore[no-untyped-def]
    assert await sp.instant("what's playing", True) is None  # not connected: the brain answers
    await connect(sp)
    sp.http.player = {"is_playing": True, "item": TRACK, "device": {"name": "Pixel 10", "volume_percent": 60}}
    assert (await sp.instant("What's playing", False))[1] == "spotify_now"  # reading is open
    assert await sp.instant("play eminem", False) is None                   # changing it is the user's alone
    assert (await sp.instant("play my lifting playlist on my phone", True)) == ("Playing your Lifting playlist on Pixel 10.", "spotify_play")
    assert (await sp.instant("next song", True)) == ("Next track.", "spotify_next")
    assert (await sp.instant("pause the music", True)) == ("Paused.", "spotify_pause")
    assert (await sp.instant("set the music volume to 40", True)) == ("Music volume 40%.", "spotify_volume")
    assert (await sp.instant("play it on the pc", True)) == ("Moved the music to TOWERPC.", "spotify_move")
    # the briefing, the inbox walk and the PC's media keys keep their words
    for t in ("play the briefing", "play it back", "play today's briefing", "next", "skip", "pause", "back", "stop"):
        assert await sp.instant(t, True) is None, t
    sp.http.player = None  # nothing playing anywhere: "pause the music" goes to the PC's media keys
    assert await sp.instant("pause the music", True) is None


async def test_the_tool_lets_only_owner_change_the_music(sp) -> None:  # type: ignore[no-untyped-def]
    await connect(sp)
    reg = ToolRegistry()
    register_spotify_tools(reg, sp)
    tool = reg.get("spotify")
    assert "said" in await reg.get("spotify_now").handler({}, ToolContext(source="autonomous"))  # reading is open
    devices = (await reg.get("spotify_now").handler({"what": "devices"}, ToolContext(source="chat")))["devices"]
    assert devices[0]["name"] == "Pixel 10" and "id" not in devices[0]  # the model never needs a device id
    from basil.brain import taint
    assert taint.is_untrusted("spotify", tool) and not taint.is_safe("spotify", tool)  # names fenced, control held
    assert taint.is_untrusted("spotify_now", reg.get("spotify_now")) and taint.is_safe("spotify_now", reg.get("spotify_now"))
    refused = await tool.handler({"action": "play", "query": "eminem"}, ToolContext(source="skill"))
    assert refused["status"] == "refused"
    ok = await tool.handler({"action": "play", "query": "eminem"}, ToolContext(source="voice"))
    assert ok["said"].startswith("Playing Eminem")


def test_a_new_client_id_means_a_new_sign_in(db) -> None:  # type: ignore[no-untyped-def]
    s = Spotify(db, http=FakeHttp())
    s.set_client_id(CID)
    db.set_setting(TOKENS_KEY, json.dumps({"refresh": "r", "access": "a", "expires_at": 9e12}))
    assert s.connected
    s.set_client_id("f" * 32)
    assert not s.connected and db.get_setting(CLIENT_KEY) == "f" * 32
    s.disconnect()
    assert db.get_setting(ACCOUNT_KEY) == ""


async def test_the_homework_mix_is_the_picks_from_liked_songs(db) -> None:  # type: ignore[no-untyped-def]
    from basil.integrations.spotify import HOMEWORK_KEY, Spotify

    s = Spotify(db)
    db.set_setting(HOMEWORK_KEY, '["spotify:track:a", "spotify:track:b"]')
    pick = await s._search("my homework mix")
    assert pick and sorted(pick["uris"]) == ["spotify:track:a", "spotify:track:b"] and "homework" in pick["label"]


def test_this_pcs_own_name_means_the_computer(sp, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """The computer's name comes from the machine (socket.gethostname()), not from a name written into the code."""
    from basil.integrations import spotify
    monkeypatch.setattr(spotify, "_PC_NAME", "desk-7")
    monkeypatch.setattr(sp, "_speaker_on_pc", lambda: "")
    monkeypatch.setattr(sp, "_speaker_was_on_pc", lambda: "")
    assert sp._wanted("play it on desk-7") == "Computer"
    assert sp._wanted("play it on the pc") == "Computer"
    assert sp._wanted("play it on desk-8") == ""


class NotPlayingHttp(FakeHttp):
    """Spotify takes the command (204) but nothing starts on the device: the Dec 7 transfer that never played."""

    def __init__(self, sticks: bool = False) -> None:
        super().__init__()
        self.sticks = sticks


@pytest.fixture
def quiet(db):  # type: ignore[no-untyped-def]
    def make(sticks: bool) -> Spotify:
        http = NotPlayingHttp(sticks)
        s = Spotify(db, http=http)
        s.open_desktop = None
        s.http = http  # type: ignore[attr-defined]

        async def no_wait(seconds: float) -> None:
            return None

        s._sleep = no_wait  # type: ignore[method-assign]
        return s
    return make


async def test_playing_is_said_only_once_spotify_shows_it_playing_there(quiet) -> None:  # type: ignore[no-untyped-def]
    """Dec 7 fix list item 10: Basil said the music moved and nothing played. Now "Playing ... on X" and "Moved the
    music to X" are said only when Spotify reports is_playing on that device; otherwise he says it didn't start."""
    sp = quiet(sticks=False)
    await connect(sp)
    said = await sp.play("my lifting playlist", "the pc")
    assert not said.startswith("Playing") and "isn't playing" in said and "TOWERPC" in said
    moved = await sp.transfer("my phone")
    assert not moved.startswith("Moved") and "isn't playing" in moved


async def test_when_it_does_start_the_reply_is_as_before(quiet) -> None:  # type: ignore[no-untyped-def]
    sp = quiet(sticks=True)
    await connect(sp)
    assert await sp.play("my lifting playlist", "the pc") == "Playing your Lifting playlist on TOWERPC."
    assert await sp.transfer("my phone") == "Moved the music to Pixel 10."
