"""PIN hashing and the confirmation gate for unlocking doors and opening the garage.

Unlocking or opening never happens on the first request. The request becomes a
*pending action*; it only runs when confirmed:

* With a PIN configured (``BASIL_PIN_HASH``), the confirmation must carry the PIN.
  Wrong PINs count toward a lockout.
* Without a PIN, a voice/chat confirmation must come in a *later* user turn than the
  request, so a single shouted sentence can never both ask and confirm.
* Only a person can ask or confirm: anything that isn't the user typing, talking or tapping
  (anomaly reactions, scheduled jobs, skills, protocols, scenarios) can never confirm.
* When the model confirms on the user's behalf, his own words in that turn must be an explicit
  yes (``said_yes``) and any PIN must be in that same message, so text the model reads
  elsewhere (an email, a web page) can never stand in for his consent.
"""
from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

DEFAULT_ITERATIONS = 200_000

# The user himself, at Basil: typing, talking or tapping. Only these may ask for or confirm an unlock or open.
PERSON_SOURCES = frozenset({"chat", "voice", "hud", "hud_button", "user", "cli"})

_AFFIRM_WORDS = {"yes", "yeah", "yep", "yup", "sure", "ok", "okay", "confirm", "confirmed", "approve", "approved",
                 "do", "it", "go", "ahead", "please", "basil", "now", "thanks", "thank", "you", "correct",
                 "affirmative"}
# "lock" isn't one of them: "ok, lock the door" asks for the opposite of what is pending (security review, SR28)
_ACTION_WORDS = {"unlock", "open", "the", "front", "back", "side", "door", "garage", "gate"}
_YES = re.compile(r"\b(yes|yeah|yep|yup|sure|ok(ay)?|confirm(ed)?|approved?|do it|go ahead|affirmative)\b", re.I)
_NO = re.compile(r"\b(no|nope|not|don'?t|cancel|stop|wait|never ?mind)\b", re.I)


def said_yes(text: str | None) -> bool:
    """Whether a person's own words are an explicit yes to a pending unlock or open.

    A bare yes ("yes", "yeah go ahead", "ok do it") counts, and so does a yes that names the action
    ("yes, unlock the front door"). Anything with a no in it, or a yes buried in an unrelated request
    ("ok, what's the weather?"), doesn't: consent is never read into words that aren't consent.
    """
    text = " ".join((text or "").split())
    if not text or _NO.search(text) or not _YES.search(text):
        return False
    words = re.findall(r"[a-z']+", text.lower())
    # a yes naming the gated action is only the action's own words: "yes, open the garage" counts, "ok open spotify"
    # doesn't (audit, Nov 29, S2: any yes word plus "open" counted, whatever was being opened)
    return all(w in _AFFIRM_WORDS or w in _ACTION_WORDS for w in words)


def yes_for_something_else(words: str, kind: str) -> bool:
    """A plain yes that names a different thing than the pending ``kind``: "yes, open the garage" never unlocks a
    door, and "yes, unlock the front door" never opens the garage (security review, Nov 30, SR28)."""
    if not said_yes(words):
        return False
    named = set(re.findall(r"[a-z]+", words.lower()))
    if "garage" in named:
        return kind != "open_garage"
    return bool(named & {"unlock", "door", "front", "back", "side", "gate"}) and kind not in ("unlock", "ha_mcp")


def hash_pin(pin: str, salt: bytes | None = None, iterations: int = DEFAULT_ITERATIONS) -> str:
    if not pin or not pin.isdigit() or not 4 <= len(pin) <= 12:
        raise ValueError("PIN must be 4 to 12 digits")
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", pin.encode(), salt, iterations)
    return f"pbkdf2_sha256${iterations}${salt.hex()}${digest.hex()}"


def verify_pin(pin: str | None, encoded: str) -> bool:
    if not pin or not encoded:
        return False
    try:
        algo, iterations, salt_hex, digest_hex = encoded.split("$")
    except ValueError:
        return False
    if algo != "pbkdf2_sha256":
        return False
    digest = hashlib.pbkdf2_hmac("sha256", str(pin).encode(), bytes.fromhex(salt_hex), int(iterations))
    return hmac.compare_digest(digest.hex(), digest_hex)


def mask_words(text: str, limit: int = 100) -> str:
    """The confirming words as they go in the audit trail: one line, short, and any run of 3+ digits (a PIN)
    replaced with dots, so the trail never holds a PIN."""
    one = " ".join((text or "").split())
    return re.sub(r"\d{3,}", "••••", one)[:limit]


class ConfirmationError(Exception):
    pass


@dataclass
class PendingAction:
    id: str
    kind: str
    description: str
    params: dict[str, Any]
    turn_id: int
    session: str
    created: float
    executor: Callable[[], Awaitable[Any]] = field(repr=False)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "description": self.description,
            "params": self.params,
            "created": self.created,
        }


class ConfirmationManager:
    def __init__(
        self,
        pin_hash: str = "",
        ttl_s: float = 120,
        max_failures: int = 5,
        lockout_s: float = 300,
        time_fn: Callable[[], float] = time.time,
    ) -> None:
        self.pin_hash = pin_hash
        self.ttl_s = ttl_s
        self.max_failures = max_failures
        self.lockout_s = lockout_s
        self._time = time_fn
        self._pending: dict[str, PendingAction] = {}
        self._done: dict[str, str] = {}  # confirmed ids and what came of them, so a late yes isn't told "expired"
        self._failures = 0
        self._locked_until = 0.0
        self.on_change: Callable[[], Any] | None = None
        # Gate audit trail: called with {"event", "id", "kind", "description", "session", "source", "reason"} for
        # every request, confirmation, refusal, cancel and expiry. It only records; it never changes a decision,
        # and a failing recorder can't block or allow anything.
        self.on_audit: Callable[[dict[str, Any]], Any] | None = None

    def _audit(self, event: str, action: PendingAction | None, action_id: str = "", source: str = "",
               reason: str = "") -> None:
        if self.on_audit is None:
            return
        try:
            self.on_audit({"event": event, "id": action.id if action else action_id,
                           "kind": action.kind if action else "", "description": action.description if action else "",
                           "session": action.session if action else "", "source": source, "reason": reason})
        except Exception:  # noqa: BLE001  (recording must never affect the gate)
            pass

    @property
    def pin_required(self) -> bool:
        return bool(self.pin_hash)

    def _purge(self) -> None:
        now = self._time()
        for key in [k for k, a in self._pending.items() if now - a.created > self.ttl_s]:
            self._audit("expired", self._pending[key])
            del self._pending[key]

    def request(
        self,
        kind: str,
        description: str,
        params: dict[str, Any],
        executor: Callable[[], Awaitable[Any]],
        turn_id: int = 0,
        session: str = "default",
    ) -> PendingAction:
        self._purge()
        action = PendingAction(
            id=secrets.token_hex(3),
            kind=kind,
            description=description,
            params=params,
            turn_id=turn_id,
            session=session,
            created=self._time(),
            executor=executor,
        )
        self._pending[action.id] = action
        self._audit("requested", action, source=session)
        self._changed()
        return action

    def list_pending(self) -> list[PendingAction]:
        self._purge()
        return list(self._pending.values())

    def cancel(self, action_id: str) -> bool:
        gone = self._pending.pop(action_id, None)
        if gone is not None:
            self._audit("cancelled", gone)
            self._changed()
        return gone is not None

    async def confirm(
        self,
        action_id: str,
        pin: str | None = None,
        source: str = "chat",
        turn_id: int | None = None,
        words: str = "",
    ) -> Any:
        """``words`` is what the user said or did to confirm, for the audit trail only (PIN digits are masked);
        it plays no part in the decision."""
        self._purge()
        action = self._pending.get(action_id)
        if action is None:
            if action_id in self._done:
                self._audit("refused", None, action_id, source, "already confirmed")
                raise ConfirmationError(f"No pending action with that id: it was already confirmed "
                                        f"{self._done[action_id]} Tell the user that, and don't set it up again unless "
                                        "the user asks.")
            self._audit("refused", None, action_id, source, "no such pending action (expired?)")
            raise ConfirmationError("No pending action with that id (it may have expired).")
        if source not in PERSON_SOURCES:
            self._audit("refused", action, source=source, reason="not a person: automated source")
            raise ConfirmationError("Autonomous and automated runs can't confirm unlocking or opening; only the user can.")
        if source != "hud_button" and yes_for_something_else(words, action.kind):
            self._audit("refused", action, source=source, reason="the yes named something else")
            raise ConfirmationError(f"That yes was for something else. Waiting: {action.description}.")
        now = self._time()
        if now < self._locked_until:
            self._audit("refused", action, source=source, reason="PIN locked out")
            raise ConfirmationError("Too many wrong PINs. Confirmation is locked for a few minutes.")
        if self.pin_required:
            if not verify_pin(pin, self.pin_hash):
                self._failures += 1
                if self._failures >= self.max_failures:
                    self._locked_until = now + self.lockout_s
                    self._failures = 0
                self._audit("refused", action, source=source, reason="wrong PIN")
                raise ConfirmationError("That PIN is not right.")
            self._failures = 0
        elif source != "hud_button":
            if turn_id is None or turn_id <= action.turn_id:
                self._audit("refused", action, source=source, reason="same turn as the request")
                raise ConfirmationError(
                    "Confirmation has to come from a separate reply, not the same request."
                )
        del self._pending[action_id]
        self._audit("confirmed", action, source=source, reason=mask_words(words))
        self._changed()
        how = "by a tap in the HUD" if source == "hud_button" else "by an earlier yes"
        self._done[action_id] = f"{how}; it's still running."
        while len(self._done) > 20:
            del self._done[next(iter(self._done))]
        result = await action.executor()
        summary = result.get("summary") if isinstance(result, dict) else None
        self._done[action_id] = f"{how}. {summary}" if summary else f"{how}."
        return result

    def _changed(self) -> None:
        if self.on_change is not None:
            self.on_change()
