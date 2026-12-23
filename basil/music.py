"""Which music service the app talks to (BASIL_MUSIC_SERVICE, default spotify; "none" turns music off).

To add one, see docs/ADDING-A-SERVICE.md: write a class with the members NoMusic has and add it to SERVICES.
"""
from __future__ import annotations

import logging
from typing import Any, Callable

log = logging.getLogger(__name__)

DEFAULT = "spotify"
OFF = "Music is turned off on this install."


class MusicError(Exception):
    """A music service's failure, as one plain sentence a person can read."""


class NoMusic:
    """Music off: every member answers at once and nothing touches the network. Also the list of members."""

    client_id = ""
    connected = False

    def __init__(self, why: str = "") -> None:
        self.why = why  # set when music is off because the chosen name isn't a service

    async def stop(self) -> None: ...

    def disconnect(self) -> None: ...

    def set_client_id(self, client_id: str) -> str:
        raise MusicError(OFF)

    def login_url(self, redirect_uri: str) -> str:
        raise MusicError(OFF)

    async def finish_login(self, code: str, state: str) -> dict[str, Any]:
        raise MusicError(OFF)

    async def play(self, query: str = "", device: str = "", shuffle: bool = False) -> str:
        return OFF

    async def transfer(self, device: str) -> str:
        return OFF

    async def control(self, action: str, value: Any = None) -> str:
        return OFF

    async def player(self, fresh: bool = False) -> dict[str, Any] | None:
        return None

    async def devices(self) -> list[dict[str, Any]]:
        return []

    async def now_line(self) -> str:
        return OFF

    async def now(self) -> dict[str, Any]:
        return {"connected": False, "now": None}

    async def status(self) -> dict[str, Any]:
        return {"off": True, "configured": False, "connected": False, "account": None, "now": None, "devices": [],
                "error": None}

    def account(self) -> dict[str, Any]:
        return {}

    def systems_line(self) -> dict[str, Any] | None:
        return {"key": "music", "label": "Music", "value": self.why, "ok": False} if self.why else None

    def offline_line(self, t: str) -> str | None:
        return None

    async def instant(self, t: str, person: bool) -> tuple[str, str] | None:
        return None

    async def prepare(self) -> None: ...

    async def duck(self, seconds: float, to: float = 0.2) -> None: ...

    async def listen(self, seconds: float) -> None: ...

    def playing_on_pc(self, within_s: float = 180.0) -> bool:
        return False

    async def song_of_the_day(self) -> dict[str, Any] | None:
        return None

    async def play_on_pc(self, uri: str, volume: int = 40) -> bool:
        return False

    async def follow_speaker(self) -> bool:
        return False

    async def find_track(self, query: str) -> dict[str, Any] | None:
        return None

    async def morning_mix(self) -> str:
        return OFF


# a factory takes the database and returns (the service, the function that registers its tools, or None)
Factory = Callable[[Any], "tuple[Any, Callable[[Any, Any], None] | None]"]


def _spotify(db: Any) -> tuple[Any, Any]:
    from .integrations.spotify import Spotify, register_spotify_tools

    return Spotify(db), register_spotify_tools


SERVICES: dict[str, Factory] = {"spotify": _spotify, "none": lambda db: (NoMusic(), None)}


def pick(name: str, db: Any) -> tuple[Any, Any]:
    """The chosen service. A name that isn't one turns music off: nothing else is picked in its place."""
    name = (name or "").strip().lower() or DEFAULT
    factory = SERVICES.get(name)
    if factory is None:
        log.warning("there's no music service called %r; music is off", name[:30])
        return NoMusic(f"off: no service called {name[:30]}"), None
    return factory(db)
