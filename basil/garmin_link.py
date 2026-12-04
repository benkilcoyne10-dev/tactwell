"""The Garmin box: sign in to Garmin Connect once from this PC, keep the sign-in token, forget the password.

garminconnect is an unofficial library, not a Garmin API. The password is passed to it once and never written down,
logged or returned; what stays is its token file in the token folder. If Garmin asks for a verification code, the
half-done sign-in waits in memory for ten minutes. Errors are fixed sentences: the library's own text can name the
account, so it is never passed on.
"""
from __future__ import annotations

import importlib.util
import logging
import threading
import time
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

TOKEN_FILES = ("garmin_tokens.json", "oauth1_token.json", "oauth2_token.json")
CODE_WAIT_S = 600.0

NOT_INSTALLED = "Garmin support isn't installed here."
RATE = "Garmin says there were too many sign-in tries. Wait a while (it can take hours), then try again."
BAD_LOGIN = "Garmin didn't accept that email and password."
BAD_CODE = "Garmin didn't accept that code. Sign in again to get a new one."
UNREACHABLE = "Couldn't sign in: Garmin didn't answer or blocked the try. Check the internet and try again later."
NOT_SAVED = "Signed in, but the sign-in couldn't be saved on this PC, so nothing was connected."
NO_WAIT = "No sign-in is waiting for a code. Sign in again."


class GarminLinkError(ValueError):
    pass


def _library() -> Any:
    try:
        from garminconnect import Garmin  # type: ignore[import-not-found]
    except ImportError as exc:
        raise GarminLinkError(NOT_INSTALLED) from exc
    return Garmin


def installed() -> bool:
    return importlib.util.find_spec("garminconnect") is not None


def _why(exc: BaseException, refused: str) -> str:
    name = type(exc).__name__
    log.warning("Garmin sign-in failed: %s", name)  # the type only
    if "TooManyRequests" in name:
        return RATE
    return refused if "Authentication" in name else UNREACHABLE


class GarminLink:
    def __init__(self, settings: Any, *, factory: Any = None, time_fn: Any = time.monotonic) -> None:
        self.settings = settings
        self._factory = factory  # tests: a fake Garmin class
        self._time = time_fn
        self._lock = threading.Lock()
        self._waiting: tuple[Any, Any, float] | None = None  # client, MFA state, expires

    def status(self) -> dict[str, Any]:
        store = Path(self.settings.garmin_tokenstore)
        saved = any((store / name).is_file() for name in TOKEN_FILES)
        env = bool(self.settings.garmin_email and self.settings.garmin_password)
        waiting = bool(self._waiting and self._waiting[2] > self._time())
        return {"available": self._factory is not None or installed(), "connected": saved or env,
                "from_env": env, "waiting_for_code": waiting}

    def sign_in(self, email: str, password: str) -> dict[str, Any]:
        if not (email and password):
            raise GarminLinkError("Enter your Garmin email and password.")
        with self._lock:
            self._waiting = None
            make = self._factory or _library()
            try:
                client = make(email, password, return_on_mfa=True)
                state = client.login()  # no token folder: a fresh sign-in, never an old saved one
            except Exception as exc:  # noqa: BLE001
                raise GarminLinkError(_why(exc, BAD_LOGIN)) from None
            client.password = None  # the library is done with it
            if state and state[0] == "needs_mfa":
                self._waiting = (client, state[1], self._time() + CODE_WAIT_S)
            else:
                self._save(client)
        return self.status()

    def code(self, code: str) -> dict[str, Any]:
        with self._lock:
            waiting, self._waiting = self._waiting, None
            if not waiting or waiting[2] <= self._time():
                raise GarminLinkError(NO_WAIT)
            if not code:
                self._waiting = waiting
                raise GarminLinkError("Enter the code Garmin sent.")
            client, state, _ = waiting
            try:
                client.resume_login(state, code)
            except Exception as exc:  # noqa: BLE001
                raise GarminLinkError(_why(exc, BAD_CODE)) from None
            self._save(client)
        return self.status()

    def _save(self, client: Any) -> None:
        store = Path(self.settings.garmin_tokenstore)
        try:
            client.client.dump(str(store))
        except Exception as exc:  # noqa: BLE001
            log.warning("Garmin sign-in not saved: %s", type(exc).__name__)
            raise GarminLinkError(NOT_SAVED) from None
        if not (store / TOKEN_FILES[0]).is_file():
            raise GarminLinkError(NOT_SAVED)

    def disconnect(self) -> dict[str, Any]:
        """Delete the saved sign-in on this PC. Garmin isn't told; numbers already pulled stay."""
        with self._lock:
            self._waiting = None
            for name in TOKEN_FILES:
                (Path(self.settings.garmin_tokenstore) / name).unlink(missing_ok=True)
        return self.status()
