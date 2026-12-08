"""Spotify for Basil: The user's music by voice and on the HUD ("Basil, play my lifting playlist", "what's playing",
"skip", "play it on my phone"). Through Spotify's own Web API with the user's account, signed in once with PKCE, so no
client secret exists to keep (a Spotify app's client ID is public by design). Music plays on any Spotify Connect
device: the phone (and through it a paired speaker or car), the PC, the tablets.

A speaker paired to the phone is reached through the phone: Basil plays on the phone, the phone plays through it.

The phone is only on Spotify's device list while Spotify on it is awake (playing, or opened a little while ago); an idle
phone drops off and nothing outside the phone can wake it (a play sent to its id gets "device
not found"). So when the user asks for the phone, the main speaker or the truck while it's asleep, Basil says so, keeps the request
for two minutes and starts it the moment he opens Spotify on the phone (unless he has started something there himself).

The user does two things once (a sign-in is his to do):
1. developer.spotify.com/dashboard: create an app ("Basil"), add the redirect URIs Basil shows (this PC's
   http://127.0.0.1:8765/oauth/spotify/callback, and the phone's Tailscale https address), tick Web API, save.
2. Paste its Client ID on Connections → Music, tap Connect, approve on Spotify's page.

Control (play, pause, skip, volume, choosing the device) needs Spotify Premium; reading what's playing and searching
work on any account. Basil plays and reads only: nothing is bought, followed, saved, deleted or shared. Tokens live in
Basil's own database and are never printed, logged, shown on the HUD or sent anywhere but accounts.spotify.com.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
import os
import random
import re
import secrets
import socket
import sys
import time
from datetime import datetime
from typing import Any
from urllib.parse import urlencode

from .. import vault
from ..music import MusicError

_PC_NAME = socket.gethostname().split(".")[0].lower()  # "play it on <this computer's name>" means this PC

log = logging.getLogger(__name__)

AUTH = "https://accounts.spotify.com/authorize"
TOKEN = "https://accounts.spotify.com/api/token"
API = "https://api.spotify.com/v1"
SCOPES = ("user-read-playback-state user-modify-playback-state user-read-currently-playing playlist-read-private "
          "playlist-read-collaborative user-library-read user-read-recently-played")
CLIENT_KEY, TOKENS_KEY, ACCOUNT_KEY = "spotify.client_id", "spotify.tokens", "spotify.account"
HOMEWORK_KEY = "spotify.homework"  # [track uri]: the calm ones from the user's Liked Songs, picked for studying
_HOMEWORK_Q = re.compile(r"(?:(?:my|the) )?(?:homework|study(?:ing)?) (?:mix|playlist|songs|music)", re.I)
STATE_TTL_S = 600
PLAYER_TTL_S = 8
CONFIRM_TRIES = 3       # looks at the player after a play or a move, before saying it's playing (Dec 7)
CONFIRM_WAIT_S = 1.0    # between those looks
PERSON_SOURCES = {"chat", "voice", "hud", "cli", "user"}
CALLBACK_PATH = "/oauth/spotify/callback"
WAKE_WAIT_S, WAKE_POLL_S = 120, 3  # how long a request for the sleeping phone waits, and how often Basil looks
DESKTOP_WAIT_S, DESKTOP_POLL_S = 15, 1.5  # Spotify opened on this PC: how long Basil waits for it to show up
DUCK_TO, DUCK_TAIL_S = 0.3, 1.0  # music at about a third while Basil talks, back up a second after he's done
# lower still, a tenth, while Basil listens to the user: a song with lyrics 5 dB under his voice garbled 28% of his words
# even with Parakeet, 8% at 10 dB under (scripts/bench_stt.py)
LISTEN_TO = 0.1
RESTORE_MEMORY_S = 120.0  # a dip that starts this soon after the last one, at that one's level, keeps its saved volume
# words that mean "the phone": the main speaker and the truck both play through it
PHONE_HINT = re.compile(r"phone|pixel|speaker|desk speaker|truck|\bcar\b", re.I)
HINT_STOP = {"the", "and", "for", "your", "our", "this", "that", "music", "spotify"}  # never a device name on their own


class SpotifyError(MusicError):
    """A Spotify answer Basil can say in plain words."""


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def pkce_pair() -> tuple[str, str]:
    verifier = _b64url(secrets.token_bytes(64))[:96]
    return verifier, _b64url(hashlib.sha256(verifier.encode()).digest())


def _open_desktop_app() -> None:
    """Open Spotify on this PC: Windows hands the spotify: link to the installed app (Store or classic)."""
    os.startfile("spotify:")  # type: ignore[attr-defined]


def _artists(item: dict[str, Any]) -> str:
    names = [a.get("name", "") for a in item.get("artists") or [] if a.get("name")]
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1] if names else ""


class Spotify:
    def __init__(self, db: Any, http: Any = None, time_fn: Any = time.time, sleep_fn: Any = None) -> None:
        """``http`` (tests): async (method, url, headers, params, form, body) -> (status, json or None)."""
        self.db = db
        self._http = http or self._aiohttp
        self.enabled: Any = lambda: True  # the app ties this to the optional-integration switch
        self._time = time_fn
        self._sleep = sleep_fn or asyncio.sleep
        self._pending: dict[str, dict[str, Any]] = {}  # state -> {verifier, redirect, at}: single use, 10 minutes
        self._player: tuple[float, dict[str, Any] | None] = (0.0, None)
        self._waiter: asyncio.Task[None] | None = None  # a request waiting for the phone's Spotify to wake
        # () -> the Bluetooth speaker on this PC that Windows plays through ({"name": "desk speaker D12"}) or None (app.py)
        self.speaker_fn: Any = None
        # () -> that speaker's name while it's off the PC's Bluetooth for a few minutes only, else "" (app.py)
        self.recent_speaker_fn: Any = None
        self.open_desktop: Any = _open_desktop_app if sys.platform.startswith("win") else None
        self._ducked: dict[str, Any] | None = None  # {restore, level, device, until} while Basil talks over music
        self._last_dip: dict[str, Any] | None = None  # {restore, level, device, at}: the latest dip, kept after it ends
        self._unducker: asyncio.Task[None] | None = None
        self.error = ""

    def stop(self) -> None:
        for task in (self._waiter, self._unducker):
            if task and not task.done():
                task.cancel()

    # ------------------------------------------------------------------ storage (never printed; tokens sealed)
    def _get(self, key: str) -> dict[str, Any]:
        text = self.db.get_setting(key, "") or ""
        if key == TOKENS_KEY:  # sealed for this Windows user on this PC (basil/vault.py)
            try:
                plain = vault.unseal(text)
            except vault.VaultError:
                log.info("spotify: the saved sign-in won't open for this user on this PC; signed out")
                return {}
            if plain and not vault.is_sealed(text):
                self.db.set_setting(key, vault.seal(plain))  # written before sealing: sealed now
            text = plain
        try:
            raw = json.loads(text or "{}")
        except ValueError:
            raw = {}
        return raw if isinstance(raw, dict) else {}

    def _set_tokens(self, tok: dict[str, Any]) -> None:
        self.db.set_setting(TOKENS_KEY, vault.seal(json.dumps(tok)))

    @property
    def client_id(self) -> str:
        return str(self.db.get_setting(CLIENT_KEY, "") or "").strip()

    def set_client_id(self, client_id: str) -> str:
        cid = (client_id or "").strip()
        if not re.fullmatch(r"[0-9a-fA-F]{32}", cid):
            raise SpotifyError("That doesn't look like a Spotify Client ID (32 letters and numbers, from the app's "
                               "page on developer.spotify.com).")
        if cid != self.client_id:
            self.db.set_setting(TOKENS_KEY, "")  # a new app means a new sign-in
        self.db.set_setting(CLIENT_KEY, cid)
        return cid

    @property
    def connected(self) -> bool:
        return bool(self.client_id and self._get(TOKENS_KEY).get("refresh"))

    def disconnect(self) -> None:
        self.db.set_setting(TOKENS_KEY, "")
        self.db.set_setting(ACCOUNT_KEY, "")
        self._player = (0.0, None)

    # ------------------------------------------------------------------ sign-in (PKCE)
    def login_url(self, redirect_uri: str) -> str:
        if not self.client_id:
            raise SpotifyError("Paste the Client ID from your Spotify app first.")
        now = self._time()
        self._pending = {s: p for s, p in self._pending.items() if now - p["at"] < STATE_TTL_S}
        verifier, challenge = pkce_pair()
        state = secrets.token_urlsafe(24)
        self._pending[state] = {"verifier": verifier, "redirect": redirect_uri, "at": now}
        return AUTH + "?" + urlencode({"client_id": self.client_id, "response_type": "code", "redirect_uri": redirect_uri,
                                       "code_challenge_method": "S256", "code_challenge": challenge, "state": state,
                                       "scope": SCOPES})

    async def finish_login(self, code: str, state: str) -> dict[str, Any]:
        """The callback: only a state Basil made for the user's own Connect tap, within 10 minutes, once."""
        pending = self._pending.pop(state or "", None)
        if pending is None or self._time() - pending["at"] > STATE_TTL_S:
            raise SpotifyError("That sign-in link is old or wasn't started here. Tap Connect on Basil again.")
        if not code:
            raise SpotifyError("Spotify didn't send a sign-in code back (did you cancel?).")
        status, data = await self._http("POST", TOKEN, {}, None, {
            "grant_type": "authorization_code", "code": code, "redirect_uri": pending["redirect"],
            "client_id": self.client_id, "code_verifier": pending["verifier"]}, None)
        if status != 200 or not data or "access_token" not in data:
            raise SpotifyError("Spotify didn't accept the sign-in: " + str((data or {}).get("error_description")
                                                                         or (data or {}).get("error") or status))
        self._save_tokens(data)
        me = await self._api("GET", "/me")
        account = {"name": (me or {}).get("display_name") or (me or {}).get("id") or "", "product": (me or {}).get("product", ""),
                   "id": (me or {}).get("id", "")}
        self.db.set_setting(ACCOUNT_KEY, json.dumps(account))
        return account

    def _save_tokens(self, data: dict[str, Any]) -> None:
        old = self._get(TOKENS_KEY)
        self._set_tokens({
            "access": data["access_token"], "refresh": data.get("refresh_token") or old.get("refresh", ""),
            "expires_at": self._time() + float(data.get("expires_in") or 3600) - 60})

    async def _token(self) -> str:
        tok = self._get(TOKENS_KEY)
        if not tok.get("refresh"):
            raise SpotifyError("Spotify isn't connected yet: Connections → Music.")
        if tok.get("access") and self._time() < float(tok.get("expires_at") or 0):
            return str(tok["access"])
        status, data = await self._http("POST", TOKEN, {}, None, {
            "grant_type": "refresh_token", "refresh_token": tok["refresh"], "client_id": self.client_id}, None)
        if status != 200 or not data or "access_token" not in data:
            if (data or {}).get("error") == "invalid_grant":
                self.disconnect()
                raise SpotifyError("Spotify signed Basil out (the sign-in was revoked). Connect it again on Connections.")
            raise SpotifyError("Spotify didn't renew the sign-in just now; try again in a minute.")
        self._save_tokens(data)
        return str(data["access_token"])

    # ------------------------------------------------------------------ the Web API
    async def _aiohttp(self, method: str, url: str, headers: dict[str, str], params: dict[str, Any] | None,
                       form: dict[str, str] | None, body: dict[str, Any] | None) -> tuple[int, Any]:
        import aiohttp

        timeout = aiohttp.ClientTimeout(total=12)
        async with aiohttp.ClientSession(timeout=timeout) as s:
            async with s.request(method, url, headers=headers, params=params, data=form, json=body) as r:
                if r.status == 204 or not (await r.read()):
                    return r.status, None
                try:
                    return r.status, await r.json(content_type=None)
                except ValueError:
                    return r.status, None

    async def _api(self, method: str, path: str, params: dict[str, Any] | None = None, body: dict[str, Any] | None = None,
                   retry: bool = True) -> Any:
        if not self.enabled():
            raise SpotifyError("Spotify is switched off (Settings, optional integrations).")
        token = await self._token()
        status, data = await self._http(method, API + path, {"Authorization": f"Bearer {token}"}, params, None, body)
        if status == 401 and retry:
            tok = self._get(TOKENS_KEY)
            tok["expires_at"] = 0
            self._set_tokens(tok)
            return await self._api(method, path, params, body, retry=False)
        if status in (200, 201, 202, 204):
            if method != "GET" and path.startswith("/me/player"):
                self._premium_seen()
            return data
        err = (data or {}).get("error") if isinstance(data, dict) else None
        reason = (err or {}).get("reason", "") if isinstance(err, dict) else ""
        message = (err or {}).get("message", "") if isinstance(err, dict) else ""
        if reason == "PREMIUM_REQUIRED" or status == 403 and "premium" in message.lower():
            raise SpotifyError("Spotify only lets apps control playback on Premium accounts.")
        if reason == "NO_ACTIVE_DEVICE" or status == 404 and "device" in message.lower():
            raise SpotifyError("NO_ACTIVE_DEVICE")
        if status == 429:
            raise SpotifyError("Spotify asked Basil to slow down; try again in a few seconds.")
        if status == 403 and "restriction" in message.lower():  # e.g. resuming what's already playing
            raise SpotifyError("Spotify wouldn't do that just now (it may already be doing it).")
        raise SpotifyError(f"Spotify said no ({status}{': ' + message if message else ''}).")

    # ------------------------------------------------------------------ what's playing, devices
    async def player(self, fresh: bool = False) -> dict[str, Any] | None:
        at, cached = self._player
        if not fresh and self._time() - at < PLAYER_TTL_S:
            return cached
        data = await self._api("GET", "/me/player")
        self._player = (self._time(), data if isinstance(data, dict) else None)
        return self._player[1]

    async def devices(self) -> list[dict[str, Any]]:
        data = await self._api("GET", "/me/player/devices") or {}
        return [{"id": d.get("id"), "name": d.get("name", ""), "type": d.get("type", ""), "active": bool(d.get("is_active")),
                 "volume": d.get("volume_percent")} for d in data.get("devices") or [] if d.get("id")]

    @staticmethod
    def describe(p: dict[str, Any] | None) -> str:
        if not p or not p.get("item"):
            return "Nothing's playing on Spotify."
        item = p["item"]
        who = _artists(item) or (item.get("show") or {}).get("name", "")
        dev = (p.get("device") or {}).get("name", "")
        verb = "Playing" if p.get("is_playing") else "Paused on"
        title = f"“{item['name']}”" if item.get("name") else "something"  # quoted: a title like "next to you" reads as one
        return f"{verb} {title}" + (f" by {who}" if who else "") + (f" on {dev}" if dev else "") + "."

    async def now_line(self) -> str:
        return self.describe(await self.player(fresh=True))

    def _pick(self, devices: list[dict[str, Any]], hint: str) -> dict[str, Any] | None:
        """A device from the user's words: "my phone", "the Pixel", "the speaker" or "the main speaker" (it plays through the
        phone), "the PC", "the tablet"; with no words, the active one, else his phone, else the first."""
        h = (hint or "").lower()
        if h:
            named = [d for d in devices if any(w in d["name"].lower() for w in re.split(r"\W+", h)
                                               if len(w) > 2 and w not in HINT_STOP)]
            if named:
                return named[0]
            wants = self._wanted(h)
            return next((d for d in devices if d["type"] == wants), None) if wants else None
        return (next((d for d in devices if d["active"]), None)
                or next((d for d in devices if d["type"] == self._wanted("")), None)
                or next((d for d in devices if d["type"] == "Smartphone"), None)
                or (devices[0] if devices else None))

    def _speaker_on_pc(self) -> str:
        """The Bluetooth speaker on this PC that Windows plays through (the main speaker D12 on the user's desk), or ""."""
        try:
            d = self.speaker_fn() if self.speaker_fn is not None else None
        except Exception:  # noqa: BLE001 - no Bluetooth reading: as if there's no speaker
            d = None
        return str(d.get("name") or "") if isinstance(d, dict) else ""

    def _speaker_was_on_pc(self) -> str:
        """The PC's speaker off its Bluetooth for a few minutes only (carried to another room, a dropped link): it's
        still this PC's, and it comes back on its own. Its name, or ""."""
        try:
            return str(self.recent_speaker_fn() or "") if self.recent_speaker_fn is not None else ""
        except Exception:  # noqa: BLE001
            return ""

    def _wanted(self, hint: str) -> str:
        """The kind of device the user's words mean. The main speaker ("the speaker") is this PC while it hangs off the PC's
        Bluetooth (or did a few minutes ago: it's reconnecting), else his phone (it plays through the Pixel then); no
        words: the PC while the speaker is on it, else his phone."""
        h = (hint or "").lower()
        pc_speaker = bool(self._speaker_on_pc()) or bool(self._speaker_was_on_pc())
        if not h:
            return "Computer" if pc_speaker else "Smartphone"
        if pc_speaker and re.search(r"speaker|edif", h):  # "edif": the main speaker as the user types it ("edifer")
            return "Computer"
        if PHONE_HINT.search(h):
            return "Smartphone"
        if re.search(r"\b(pc|computer|laptop|desktop)\b", h) or (_PC_NAME and re.search(rf"\b{re.escape(_PC_NAME)}\b", h)):
            return "Computer"
        return "Tablet" if "tablet" in h else ""

    def _where(self, device: dict[str, Any]) -> str:
        """How a reply names where the music is: the speaker it comes out of ("the main speaker") when that's this PC's."""
        spk = self._speaker_on_pc()
        if device.get("type") == "Computer" and spk:
            return "the desk speaker" if "desk speaker" in spk.lower() else f"the {spk}"
        gone = self._speaker_was_on_pc() if device.get("type") == "Computer" else ""
        if gone:
            name = "the desk speaker" if "desk speaker" in gone.lower() else f"the {gone}"
            return f"the PC, and {name} as soon as it's back on the PC's Bluetooth"
        return str(device.get("name") or "")

    async def _wake_pc(self, devices: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Spotify isn't running on this PC: unlike the phone, Basil can open it himself, then waits up to 15 seconds
        for it to show up on Spotify."""
        if any(d["type"] == "Computer" for d in devices) or self.open_desktop is None:
            return devices
        try:
            self.open_desktop()
        except Exception as exc:  # noqa: BLE001
            log.info("spotify: couldn't open the app on this PC: %s", type(exc).__name__)
            return devices
        waited = 0.0
        while waited < DESKTOP_WAIT_S:
            await self._sleep(DESKTOP_POLL_S)
            waited += DESKTOP_POLL_S
            devices = await self.devices()
            if any(d["type"] == "Computer" for d in devices):
                break
        return devices

    async def _on_pc(self, act: Any) -> dict[str, Any] | None:
        """Spotify refused the PC (closed, though it can still be on the device list): open the app and try ``act``
        until it takes, up to the same 15 seconds. The device it took, or None."""
        if self.open_desktop is None:
            return None
        try:
            self.open_desktop()
        except Exception as exc:  # noqa: BLE001
            log.info("spotify: couldn't open the app on this PC: %s", type(exc).__name__)
            return None
        waited = 0.0
        while waited < DESKTOP_WAIT_S:
            await self._sleep(DESKTOP_POLL_S)
            waited += DESKTOP_POLL_S
            pc = next((d for d in await self.devices() if d["type"] == "Computer"), None)
            if pc is None:
                continue
            try:
                await act(pc["id"])
                return pc
            except SpotifyError as exc:
                if str(exc) != "NO_ACTIVE_DEVICE":
                    raise
        return None

    # ------------------------------------------------------------------ control (the user only)
    async def _search(self, query: str) -> dict[str, Any] | None:
        """What "play X" means: one of the user's own playlists by name first, then the best playlist / artist / track."""
        q = query.strip()
        if _HOMEWORK_Q.fullmatch(q):
            try:
                mine = [u for u in json.loads(self.db.get_setting(HOMEWORK_KEY, "") or "[]") if isinstance(u, str)]
            except (ValueError, TypeError):
                mine = []
            if mine:
                return {"uris": random.sample(mine, min(len(mine), 80)), "label": "your homework mix"}
            q = "Deep Focus"  # nothing picked yet
        if re.fullmatch(r"(?:(?:my|the) )?(?:liked|saved) (?:songs|tracks|music)(?: playlist)?", q, re.I):
            # Liked Songs isn't in /me/playlists or search: it's the account's "collection"
            return {"context_uri": f"spotify:user:{self.account()['id']}:collection", "label": "your liked songs"}
        plist =re.sub(r"\b(my|the|playlist)\b", " ", q, flags=re.I).strip().lower()
        if re.search(r"\bplaylist\b", q, re.I) or q.lower().startswith("my "):
            mine = await self._api("GET", "/me/playlists", {"limit": 50}) or {}
            for p in mine.get("items") or []:
                if p and plist and plist in str(p.get("name", "")).lower():
                    return {"context_uri": p["uri"], "label": f"your {p['name']} playlist"}
        by = re.match(r"^(?P<song>.+?) by (?P<artist>.+)$", q, re.I)
        found = await self._api("GET", "/search", {"q": f"track:{by['song']} artist:{by['artist']}" if by else q,
                                                    "type": "track" if by else "track,artist,playlist", "limit": 5}) or {}
        if not by:
            if re.search(r"\bplaylist\b", q, re.I):
                pl = [p for p in (found.get("playlists") or {}).get("items") or [] if p]
                if pl:
                    return {"context_uri": pl[0]["uri"], "label": f"the {pl[0]['name']} playlist"}
            artists = [a for a in (found.get("artists") or {}).get("items") or [] if a]
            if artists and artists[0].get("name", "").lower() == q.lower():
                return {"context_uri": artists[0]["uri"], "label": artists[0]["name"]}
        tracks = [t for t in (found.get("tracks") or {}).get("items") or [] if t]
        if tracks:
            t = tracks[0]
            return {"uris": [t["uri"]], "label": f"“{t['name']}” by {_artists(t)}"}
        return None

    async def play(self, query: str = "", device: str = "") -> str:
        devices = await self.devices()
        choosing = bool(device) or not any(d["active"] for d in devices)
        if choosing and self._wanted(device) == "Computer":
            devices = await self._wake_pc(devices)  # this PC's Spotify isn't open: Basil opens it
        target = self._pick(devices, device) if choosing else None
        if choosing and not device and target is None:  # Spotify is open nowhere: open it on this PC
            devices = await self._wake_pc(devices)
            target = self._pick(devices, "")
        asleep = bool(device and target is None and self._wanted(device) == "Smartphone")  # the phone isn't listed
        if device and target is None and self._wanted(device) == "Computer":
            return "Spotify didn't come up on this PC. Open it once and ask me again."
        if device and target is None and not asleep:
            names = ", ".join(d["name"] for d in devices) or "none"
            return f"I don't see {device} on Spotify right now (I can see: {names})."
        body: dict[str, Any] = {}
        label = ""
        if query and query.strip().lower() not in ("music", "some music", "something", "my music", "spotify"):
            pick = await self._search(query)
            if pick is None:
                return f"I couldn't find {query} on Spotify."
            label = pick.pop("label")
            body = pick
        if asleep:
            self._wait_for_phone(lambda phone: self._api("PUT", "/me/player/play", {"device_id": phone}, body or None))
            where = {"the desk speaker": " on the desk speaker", "the truck": " in the truck"}.get(self._place(device), " there")
            return f"Spotify's asleep on your Pixel. Open Spotify on your phone and I'll start {label or 'the music'}{where}."
        if not body:  # "play music" on the device that's already playing: nothing to do (Spotify refuses a resume then)
            p = await self.player(fresh=True) or {}
            dev = p.get("device") or {}
            if p.get("is_playing") and (target is None or dev.get("id") == target["id"]):
                return "Already playing" + (f" on {self._where(dev)}" if dev.get("name") else "") + "."
        def start(device_id: str | None) -> Any:
            return self._api("PUT", "/me/player/play", {"device_id": device_id} if device_id else None, body or None)

        try:
            await start(target["id"] if target else None)
        except SpotifyError as exc:
            if str(exc) != "NO_ACTIVE_DEVICE":
                raise
            if target is None and self._pick(devices, "") is not None:  # nothing was active: name one
                target = self._pick(devices, "")
                await start(target["id"])
            elif self.open_desktop is not None and (target is None or target["type"] == "Computer"):
                target = await self._on_pc(start)
                if target is None:
                    return "Spotify didn't come up on this PC. Open it once and ask me again."
            elif target is None:
                return "Spotify isn't open on any of your devices. Open it on your phone once, then ask me again."
            else:
                raise
        self._player = (0.0, None)
        if not await self._playing_on(target["id"] if target else None):
            return self._not_started(target)
        where = f" on {self._where(target)}" if target else ""
        return f"Playing {label}{where}." if label else f"Playing{where}." if where else "Playing."

    async def transfer(self, device: str) -> str:
        devices = await self.devices()
        if self._wanted(device) == "Computer":
            devices = await self._wake_pc(devices)  # this PC's Spotify isn't open: Basil opens it
        target = self._pick(devices, device)
        if target is None and device and self._wanted(device) == "Smartphone":
            self._wait_for_phone(lambda phone: self._api("PUT", "/me/player", None, {"device_ids": [phone], "play": True}))
            place = self._place(device)
            return f"Spotify's asleep on your Pixel. Open Spotify on your phone and I'll move the music {'to ' + place if place else 'there'}."
        if target is None:
            return f"I don't see {device or 'that'} on Spotify right now. Open Spotify on it once and ask again."
        def move(device_id: str) -> Any:
            return self._api("PUT", "/me/player", None, {"device_ids": [device_id], "play": True})

        try:
            await move(target["id"])
        except SpotifyError as exc:
            if str(exc) != "NO_ACTIVE_DEVICE" or target["type"] != "Computer":
                raise
            target = await self._on_pc(move)
            if target is None:
                return "Spotify didn't come up on this PC. Open it once and ask me again."
        self._player = (0.0, None)
        if not await self._playing_on(target["id"]):
            return self._not_started(target)
        return f"Moved the music to {self._where(target)}."

    # ------------------------------------------------------------------ said only once it's true
    async def _playing_on(self, device_id: str | None) -> bool:
        """Spotify answers 204 to a play or a move and sometimes nothing starts (Dec 7: "moved" and silence). Only
        when it reports is_playing on that device (any device, when none was named) is it called playing."""
        for i in range(CONFIRM_TRIES):
            if i:
                await self._sleep(CONFIRM_WAIT_S)
            try:
                p = await self.player(fresh=True) or {}
            except Exception:  # noqa: BLE001 - can't look: don't claim it
                continue
            if p.get("is_playing") and (device_id is None or (p.get("device") or {}).get("id") == device_id):
                return True
        log.info("spotify: the play was accepted but nothing is playing on %s", device_id or "any device")
        return False

    def _not_started(self, target: dict[str, Any] | None) -> str:
        where = self._where(target) if target else "your devices"
        return (f"I asked Spotify to play on {where}, but it isn't playing there. Check that Spotify is open on it "
                "and ask me again.")

    # ------------------------------------------------------------------ the sleeping phone
    @staticmethod
    def _place(hint: str) -> str:
        """What plays through the phone, by the user's words: the main speaker, the truck, or just the phone ("")."""
        h = hint.lower()
        return "the desk speaker" if re.search(r"speaker|desk speaker", h) else "the truck" if re.search(r"truck|\bcar\b", h) else ""

    def _wait_for_phone(self, act: Any) -> None:
        """Keep one request for the sleeping phone (a newer one replaces it) and run it when the Pixel shows up."""
        self.stop()
        self._waiter = asyncio.get_running_loop().create_task(self._phone_wakes(act))

    async def _phone_wakes(self, act: Any) -> None:
        deadline = self._time() + WAKE_WAIT_S
        while self._time() < deadline:
            await self._sleep(WAKE_POLL_S)
            try:
                phone = next((d for d in await self.devices() if d["type"] == "Smartphone"), None)
                if phone is None:
                    continue
                p = await self.player(fresh=True) or {}
            except Exception as exc:  # noqa: BLE001 - the network or Spotify: look again next round
                log.info("spotify: waiting for the phone: %s", exc if isinstance(exc, SpotifyError) else type(exc).__name__)
                continue
            if p.get("is_playing") and (p.get("device") or {}).get("id") == phone["id"]:
                return  # he started something on the phone himself: his choice stands
            try:
                await act(phone["id"])
                log.info("spotify: the phone woke; started what the user asked for")
            except Exception as exc:  # noqa: BLE001 - one try once it's awake; never a loop of failures
                log.info("spotify: the phone woke but the play failed: %s", exc if isinstance(exc, SpotifyError) else type(exc).__name__)
            self._player = (0.0, None)
            return

    # ------------------------------------------------------------------ the welcome-home song
    async def song_of_the_day(self) -> dict[str, Any] | None:
        """The track the user played most in the last day (recently-played), as {title, artist, uri}, or None."""
        if not self.connected:
            return None
        data = await self._api("GET", "/me/player/recently-played", {"limit": 50}) or {}
        since = self._time() - 86400
        counts: dict[str, list[Any]] = {}
        for row in data.get("items") or []:
            track = row.get("track") or {}
            try:
                played = datetime.fromisoformat(str(row.get("played_at", "")).replace("Z", "+00:00")).timestamp()
            except ValueError:
                continue
            if played >= since and track.get("uri"):
                entry = counts.setdefault(track["uri"], [0, played, track])
                entry[0] += 1
                entry[1] = max(entry[1], played)
        if not counts:
            return None
        _, _, track = max(counts.values(), key=lambda e: (e[0], e[1]))  # most plays, then the latest
        return {"title": track.get("name", ""), "artist": _artists(track), "uri": track["uri"]}

    async def play_on_pc(self, uri: str, volume: int = 40) -> bool:
        """Play one track on this PC (out of the main speaker when it's connected) at a gentle volume, but only when
        nothing is playing anywhere: never takes music away from his phone. True when it started."""
        if not self.connected:
            return False
        p = await self.player(fresh=True)
        if p and p.get("is_playing"):
            return False
        devices = await self._wake_pc(await self.devices())
        pc = next((d for d in devices if d["type"] == "Computer"), None)
        if pc is None:
            return False
        await self._api("PUT", "/me/player/volume", {"volume_percent": max(0, min(100, int(volume))), "device_id": pc["id"]})
        await self._api("PUT", "/me/player/play", {"device_id": pc["id"]}, {"uris": [uri]})
        self._player = (0.0, None)
        return True

    # ------------------------------------------------------------------ music down while Basil talks
    async def prepare(self) -> None:
        """Before Basil speaks (while his voice is being made): freshen what's playing."""
        if not self.connected or self._time() - self._player[0] < PLAYER_TTL_S:
            return
        try:
            await self.player(fresh=True)
        except Exception:  # noqa: BLE001 - no music check: no ducking, never a failed reply
            log.debug("spotify: what's playing, before Basil speaks", exc_info=True)

    def playing_on_pc(self, within_s: float = 180.0) -> bool:
        """A song playing on this PC (out of the main speaker), as Spotify last said within ``within_s``: no call out, so the
        voice checks can ask it mid-turn. Lines of the song in the follow-up window ("Oh, everything is
        an eye.", "Where's the case we used to be?") were taken for the user answering Basil, six times in a row."""
        at, p = self._player
        if not p or self._time() - at > within_s or not p.get("is_playing"):
            return False
        return (p.get("device") or {}).get("type") == "Computer"

    async def listen(self, seconds: float) -> None:
        """Basil is listening to the user (the question after "hey basil", his answer to Basil's question, the user talking): the
        music goes lower still, to a tenth, so the speakerphone hears him and not the song. Back up afterwards like any dip."""
        await self.duck(seconds, to=LISTEN_TO)

    async def duck(self, seconds: float, to: float = DUCK_TO) -> None:
        """Basil is about to talk. Music playing on this PC comes out of the same speaker (the main speaker), so it drops to
        about a third until he's done, then comes back, unless the user set the volume himself meanwhile. The phone needs
        none of this: Android lowers Spotify for Basil's voice on its own. ``to``: a deeper dip (listen())."""
        if not self.connected:
            return
        at, p = self._player
        if p is None or self._time() - at > 2 * PLAYER_TTL_S or not p.get("is_playing"):
            return
        dev = p.get("device") or {}
        vol = dev.get("volume_percent")
        if dev.get("type") != "Computer" or not dev.get("id") or not isinstance(vol, (int, float)):
            return
        until = self._time() + max(0.5, float(seconds)) + DUCK_TAIL_S
        if self._ducked is not None:  # he's still talking (one clip after another): keep it down longer
            self._ducked["until"] = max(self._ducked["until"], until)
            deeper = max(3, round(self._ducked["restore"] * to))
            if deeper < self._ducked["level"] - 1:  # now he's listening, not talking: lower still (never back up)
                await self._api("PUT", "/me/player/volume", {"volume_percent": deeper, "device_id": self._ducked["device"]})
                if self._ducked is not None:
                    self._ducked["level"] = deeper
                if self._last_dip is not None:
                    self._last_dip["level"] = deeper
            return
        restore = int(vol)
        last = self._last_dip
        if (last and last["device"] == dev["id"] and self._time() - last["at"] < RESTORE_MEMORY_S
                and abs(restore - last["level"]) <= 3 and last["restore"] > restore):
            # the volume read is the last dip's own level (a dip that began as the one before was coming back up):
            # The user's volume is the one that dip saved. The music was left at 5 of his 61.
            restore = last["restore"]
        level = max(5 if to >= DUCK_TO else 3, round(restore * to))
        if level >= vol and restore == int(vol):
            return
        await self._api("PUT", "/me/player/volume", {"volume_percent": level, "device_id": dev["id"]})
        self._ducked = {"restore": restore, "level": level, "device": dev["id"], "until": until}
        self._last_dip = {"restore": restore, "level": level, "device": dev["id"], "at": self._time()}
        self._unducker = asyncio.get_running_loop().create_task(self._unduck())

    async def _unduck(self) -> None:
        while self._ducked is not None and self._time() < self._ducked["until"]:
            await self._sleep(min(1.0, max(0.05, self._ducked["until"] - self._time())))
        d, self._ducked = self._ducked, None
        if d is None:
            return  # The user set the volume himself meanwhile: his stands
        for attempt in (1, 2):
            try:
                p = await self.player(fresh=True) or {}
                dev = p.get("device") or {}
                if dev.get("id") == d["device"] and abs((dev.get("volume_percent") or 0) - d["level"]) <= 3:
                    # what's cached says his volume from here on: a dip that starts meanwhile saves that, not the dip's
                    dev["volume_percent"] = d["restore"]
                    self._player = (self._time(), p)
                    await self._api("PUT", "/me/player/volume", {"volume_percent": d["restore"], "device_id": d["device"]})
                else:
                    # A dip to 6 of the user's 57 was never brought back, with nothing to say why
                    log.info("spotify: left the volume as it is after a dip (now %s on %s; dipped to %s of %s on %s)",
                             dev.get("volume_percent"), "the same device" if dev.get("id") == d["device"]
                             else (dev.get("name") or "no device"), d["level"], d["restore"],
                             "that device")
                break  # back up, or he moved it himself (another device, another volume): leave it
            except Exception as exc:  # noqa: BLE001 - one more try, then say so in the log
                if attempt == 2:
                    log.info("spotify: couldn't bring the music back up: %s", exc if isinstance(exc, SpotifyError) else type(exc).__name__)
                else:
                    await self._sleep(2)
        self._player = (0.0, None)

    def _premium_seen(self) -> None:
        """Spotify takes playback commands only from Premium accounts, so one that worked says the plan (Basil doesn't
        ask for the scope that would show it)."""
        acct = self.account()
        if acct and acct.get("product") != "premium":
            self.db.set_setting(ACCOUNT_KEY, json.dumps({**acct, "product": "premium"}))

    async def control(self, action: str, value: Any = None) -> str:
        if action == "pause":
            await self._api("PUT", "/me/player/pause")
            reply = "Paused."
        elif action == "resume":
            if ((await self.player(fresh=True)) or {}).get("is_playing"):
                return "Already playing."
            await self._api("PUT", "/me/player/play")
            reply = "Playing."
        elif action == "next":
            await self._api("POST", "/me/player/next")
            reply = "Next track."
        elif action == "previous":
            await self._api("POST", "/me/player/previous")
            reply = "Back one."
        elif action == "volume":
            pct = max(0, min(100, int(value)))
            self._ducked = None  # his own volume: nothing to bring back afterwards
            await self._api("PUT", "/me/player/volume", {"volume_percent": pct})
            reply = f"Music volume {pct}%."
        elif action == "shuffle":
            await self._api("PUT", "/me/player/shuffle", {"state": "true" if value else "false"})
            reply = "Shuffle on." if value else "Shuffle off."
        else:
            raise SpotifyError(f"I don't know how to {action} on Spotify.")
        self._player = (0.0, None)
        return reply

    # ------------------------------------------------------------------ for the HUD and Systems
    def account(self) -> dict[str, Any]:
        return self._get(ACCOUNT_KEY)

    async def status(self) -> dict[str, Any]:
        out: dict[str, Any] = {"configured": bool(self.client_id), "connected": self.connected, "account": self.account(),
                               "now": None, "devices": [], "error": ""}
        if not self.connected:
            return out
        try:
            out["now"] = self._now_of(await self.player())
            out["devices"] = await self.devices()
        except SpotifyError as exc:
            out["error"] = str(exc)
        except Exception as exc:  # noqa: BLE001 - the network: say it, don't crash the page
            out["error"] = f"Couldn't reach Spotify: {type(exc).__name__}"
        return out

    def _now_of(self, p: dict[str, Any] | None) -> dict[str, Any] | None:
        """What's playing, as the HUD shows it: "where" names the speaker it comes out of ("the main speaker")."""
        if not p or not p.get("item"):
            return None
        item = p["item"]
        images = (item.get("album") or {}).get("images") or []
        dev = p.get("device") or {}
        return {"title": item.get("name", ""), "artist": _artists(item) or (item.get("show") or {}).get("name", ""),
                "album": (item.get("album") or {}).get("name", ""),
                "art": images[-2]["url"] if len(images) > 1 else images[0]["url"] if images else "",
                "playing": bool(p.get("is_playing")), "progress_ms": p.get("progress_ms") or 0,
                "duration_ms": item.get("duration_ms") or 0, "device": dev.get("name", ""),
                "where": self._where(dev) if dev.get("name") else "", "volume": dev.get("volume_percent")}

    async def now(self) -> dict[str, Any]:
        """Today's tile and the wall: what's playing, one cached look (the 8-second player cache), no device list."""
        if not self.connected:
            return {"connected": False, "now": None}
        try:
            return {"connected": True, "now": self._now_of(await self.player())}
        except SpotifyError as exc:
            return {"connected": True, "now": None, "error": str(exc)}
        except Exception as exc:  # noqa: BLE001 - the network: say it, don't break Today
            return {"connected": True, "now": None, "error": f"Couldn't reach Spotify: {type(exc).__name__}"}

    def systems_line(self) -> dict[str, Any] | None:
        if not self.client_id:
            return None
        if not self.connected:
            return {"key": "spotify", "label": "Spotify", "value": "not signed in", "ok": False}
        product = self.account().get("product", "")
        return {"key": "spotify", "label": "Spotify", "value": "connected" + (" · Premium" if product == "premium" else ""),
                "ok": True}

    # ------------------------------------------------------------------ voice, in code
    _NOW = re.compile(r"^(?:what(?:'s| is) (?:playing|this song|the song|on spotify)|what song is this|who sings this"
                      r"|what am i listening to)$", re.I)
    # "play the briefing", "play it back" and friends are Basil's own players, never a Spotify search
    _NOT_MUSIC = (r"(?!(?:(?:the|my|today'?s|this morning'?s|tonight'?s|the morning|the evening|that|this) )?"
                  r"(?:briefing|debrief|recap|episode|summary|update|news|messages?|voicemail|again|back|it again|"
                  r"that again|it back|that back|timer|alarm)\b)")
    _PLAY = re.compile(r"^play " + _NOT_MUSIC + r"(?P<q>.+?)(?: (?:on|through|in) (?P<dev>spotify|(?:my |the )?(?:phone|"
                       r"pixel|speaker|desk speaker(?: speaker)?|pc|computer|laptop|tablet|truck)))?$", re.I)
    _MOVE = re.compile(r"^(?:play (?:it|this|the music|that) on|move (?:the music|it|this) to|switch (?:the music|it) to) "
                       r"(?P<dev>.+)$", re.I)
    # every control names the music: a bare "next", "skip", "back" or "pause" belongs to the inbox walk, the spoken
    # briefing's chapters and the PC's media keys, which come later in the turn
    _CTRL = [
        (re.compile(r"^(?:pause|stop) (?:the )?(?:music|song|spotify)$", re.I), "pause"),
        (re.compile(r"^(?:resume|unpause) (?:the )?(?:music|song|spotify)$|^keep the music (?:going|playing)$", re.I), "resume"),
        (re.compile(r"^(?:skip|next)(?: this| the)? (?:song|track)$|^play the next (?:song|track)$", re.I), "next"),
        (re.compile(r"^(?:previous|last|go back a|play the last|play the previous) (?:song|track)$", re.I), "previous"),
        (re.compile(r"^(?:shuffle (?:my |the )?music|turn on shuffle)$", re.I), "shuffle_on"),
    ]
    _VOL = re.compile(r"^(?:set )?(?:the )?(?:music|spotify) volume(?: to)? (?P<n>\d{1,3})(?: ?%| percent)?$"
                      r"|^turn the music (?P<dir>up|down)$", re.I)

    async def instant(self, t: str, person: bool) -> tuple[str, str] | None:
        """Instant music (cos/instant.py extras). Reading what's playing is open; changing it is the user's alone. Pause,
        skip and back are only claimed while Spotify is playing somewhere; otherwise the PC's media keys take them."""
        if not self.connected:
            return None
        try:
            if self._NOW.match(t):
                return await self.now_line(), "spotify_now"
            if not person:
                return None
            m = self._MOVE.match(t)
            if m:
                return await self.transfer(m.group("dev")), "spotify_move"
            m = self._VOL.match(t)
            if m:
                if m.group("dir"):
                    p = await self.player(fresh=True)
                    cur = ((p or {}).get("device") or {}).get("volume_percent") or 50
                    return await self.control("volume", cur + (15 if m.group("dir").lower() == "up" else -15)), "spotify_volume"
                return await self.control("volume", int(m.group("n"))), "spotify_volume"
            for rx, action in self._CTRL:
                if rx.match(t):
                    p = await self.player(fresh=True)
                    active = bool(p and p.get("device"))
                    if action in ("pause", "next", "previous") and not (active and p and (p.get("is_playing") or action != "pause")):
                        return None  # Spotify isn't playing anywhere: the PC's media keys handle it
                    if action == "shuffle_on":
                        return await self.control("shuffle", True), "spotify_shuffle"
                    return await self.control(action), f"spotify_{action}"
            m = self._PLAY.match(t)
            if m:
                q, dev = m.group("q"), m.group("dev") or ""
                if dev.lower() == "spotify":
                    dev = ""
                if re.fullmatch(r"(?:it|this|that|the music|music|some music|something|my music)", q, re.I):
                    q = ""  # "play music": carry on where it left off
                return await self.play(q, dev), "spotify_play"
        except SpotifyError as exc:
            msg = str(exc)
            return ("Spotify isn't open on any of your devices. Open it on your phone once, then ask me again."
                    if msg == "NO_ACTIVE_DEVICE" else msg), "spotify_error"
        return None


def register_spotify_tools(registry: Any, sp: Spotify) -> None:
    from ..skills.registry import Tool, ToolContext, obj_schema

    async def spotify_now(a: dict[str, Any], c: ToolContext) -> Any:
        try:
            if str(a.get("what") or "playing") == "devices":
                return {"devices": [{k: d[k] for k in ("name", "type", "active", "volume")} for d in await sp.devices()]}
            return {"said": await sp.now_line()}
        except SpotifyError as exc:
            return {"error": str(exc)}

    async def spotify(a: dict[str, Any], c: ToolContext) -> Any:
        action = str(a.get("action") or "")
        try:
            if getattr(c, "source", "") not in PERSON_SOURCES:
                return {"status": "refused", "reason": "Only the user changes what's playing."}
            if action == "play":
                return {"said": await sp.play(str(a.get("query") or ""), str(a.get("device") or ""))}
            if action == "transfer":
                return {"said": await sp.transfer(str(a.get("device") or ""))}
            return {"said": await sp.control(action, a.get("volume"))}
        except SpotifyError as exc:
            msg = str(exc)
            return {"error": "Spotify isn't open on any device; ask the user to open it on his phone once."
                    if msg == "NO_ACTIVE_DEVICE" else msg}

    # Song, artist and playlist names are other people's words (a public playlist can be named anything), so both
    # tools' results reach the model fenced; reading changes nothing, controlling is held after outside content.
    registry.register(Tool(
        "spotify_now", "What's playing on the user's Spotify and where (what='playing'), or his Spotify devices "
        "(what='devices'). Reads only.",
        obj_schema({"what": {"type": "string", "enum": ["playing", "devices"]}}), spotify_now, category="media"))
    registry.register(Tool(
        "spotify", "Control the user's Spotify, only when he asks: play a song / artist / playlist (query; his own playlists "
        "match first; 'liked songs' plays his Liked Songs), pause, resume, next, previous, volume (0-100), or move the music to a device. 'The speaker' "
        "means wherever his main speaker is connected (this PC while it's on the PC's Bluetooth).",
        obj_schema({"action": {"type": "string", "enum": ["play", "pause", "resume", "next", "previous", "volume",
                                                           "transfer"]},
                    "query": {"type": "string"}, "device": {"type": "string"},
                    "volume": {"type": "integer", "minimum": 0, "maximum": 100}}, ["action"]),
        spotify, category="media", meta={"untrusted": True, "acts": True}))
