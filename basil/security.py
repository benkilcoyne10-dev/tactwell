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

import asyncio
import hashlib
import hmac
import logging
import re
import secrets
import time
from contextvars import ContextVar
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
    # doesn't (any yes word plus "open" must not count, whatever is being opened)
    return all(w in _AFFIRM_WORDS or w in _ACTION_WORDS for w in words)


def yes_for_something_else(words: str, kind: str) -> bool:
    """A plain yes that names a different thing than the pending ``kind``: "yes, open the garage" never unlocks a
    door, and "yes, unlock the front door" never opens the garage."""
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


def same_secret(given: str, real: str) -> bool:
    """Compared in constant time, whatever the letters: compare_digest raises on a string that isn't ASCII, so a made-up
    token with an umlaut was a 500 with a traceback instead of a refusal that counts."""
    return hmac.compare_digest(given.encode("utf-8", "surrogatepass"), real.encode("utf-8", "surrogatepass"))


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


_DIGIT = r"(?:\d|\b(?:zero|oh|one|two|three|four|five|six|seven|eight|nine)\b)"
_PIN_RUN = _DIGIT + r"(?:[\s,.-]*" + _DIGIT + r"){3,11}(?!\d)"
_PIN_AFTER = re.compile(
    r"(\b(?:pin|passcode|pass code)\b(?:\s+(?:code|number))?\s*(?:is\b|was\b|[:=#,])?\s*)" + _PIN_RUN, re.I)
_PIN_ALONE = re.compile(r"^(\s*(?:(?:yes|confirm(?:ed)?)\b[\s,.:]*)?)" + _PIN_RUN + r"(?=[\s.!]*$)", re.I)


def mask_pin(text: str) -> str:
    """What was typed or said, as it goes into history (SR19): digits that follow "PIN" or "passcode", or a message
    that is only a code, become dots. Other numbers (years, prices, phone numbers in a sentence) stay."""
    return _PIN_ALONE.sub(r"\1••••", _PIN_AFTER.sub(r"\1••••", text or ""))


_WORD_DIGIT = {"zero": "0", "oh": "0", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6",
               "seven": "7", "eight": "8", "nine": "9"}
# the runs a PIN can be in: after "pin", "code" or "passcode" (said or typed, digits or words), or digits on their own
_KEYED = re.compile(r"\b(?:pin|passcode|pass code|code)\b(?:\s+(?:code|number))?\s*(?:is\b|was\b|[:=#,])?\s*("
                    + _PIN_RUN + ")", re.I)
_BARE = re.compile(r"(?<!\d)\d{4,12}(?!\d)")


def _pin_runs(text: str) -> list[tuple[int, int, str]]:
    runs = [(m.start(1), m.end(1), m.group(1)) for m in _KEYED.finditer(text)]
    runs += [(m.start(), m.end(), m.group()) for m in _BARE.finditer(text)]
    return [(a, z, "".join(_WORD_DIGIT.get(t.lower(), t) for t in re.findall(r"\d|[a-z]+", run, re.I)))
            for a, z, run in runs]


def might_hold_pin(text: str) -> bool:
    """Cheap: whether ``text`` has a run ``hide_pin`` would check."""
    return bool(text) and bool(_KEYED.search(text) or _BARE.search(text))


def hide_pin(text: str, pin_hash: str, most: int = 4) -> str:
    """``text`` with the user's PIN replaced with dots wherever it stands, as digits or said as words: for the chat
    history and the events every screen gets. Only runs that check out against the PIN's hash are hidden, at most
    ``most`` different ones are checked, since each check is slow on purpose."""
    if not text or not pin_hash:
        return text
    runs = _pin_runs(text)
    checked: dict[str, bool] = {}
    for digits in dict.fromkeys(d for *_, d in runs):
        if len(checked) >= most:
            break
        checked[digits] = verify_pin(digits, pin_hash)
    out, at = [], 0
    for a, z, digits in sorted(runs):
        if a >= at and checked.get(digits):
            out += [text[at:a], "••••"]
            at = z
    return "".join(out) + text[at:]


async def shown_text(text: str, pin_hash: str) -> str:
    """What the user typed or said, as the history and every screen get it: a PIN in any form becomes dots."""
    out = mask_pin(text)
    if pin_hash and might_hold_pin(out):
        out = await asyncio.to_thread(hide_pin, out, pin_hash)
    return out


def no_pin(args: Any) -> Any:
    """A tool call's input as the screens and the turn's record get it: any PIN replaced with dots."""
    return {**args, "pin": "••••"} if isinstance(args, dict) and args.get("pin") else args


class ConfirmationError(Exception):
    pass


# Set by the server for every request: "could this turn be Basil's own code pressing the user's button?" (SR13). A
# context variable, so chat, voice and socket turns carry it down to whatever approves something.
OWN_CODE: ContextVar[Callable[[], bool] | None] = ContextVar("own_code", default=None)
OWN_CODE_REFUSAL = "a command or skill Basil started is running on this PC; say or tap it again when it's done"


def pressed_by_own_code() -> bool:
    check = OWN_CODE.get()
    return check is not None and check()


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

    def done_note(self, action_id: str) -> str:
        """How an already-confirmed action went through ("" if it never did), so a late confirm isn't told "nothing's waiting"."""
        return self._done.get(action_id, "")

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
        if pressed_by_own_code():
            self._audit("refused", action, source=source, reason="Basil's own code is running on this PC")
            raise ConfirmationError(f"Not yet: {OWN_CODE_REFUSAL}.")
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
        try:
            result = await action.executor()
        except Exception as exc:
            # every caller says a ConfirmationError aloud or on screen; anything else left the user hearing nothing
            logging.getLogger(__name__).exception("confirmed action %s (%s) failed", action_id, action.kind)
            self._done[action_id] = f"{how}, but it hit an error and may not have happened."
            raise ConfirmationError(f"That hit an error and may not have happened: {action.description}. "
                                    "Check before trying again.") from exc
        summary = result.get("summary") if isinstance(result, dict) else None
        self._done[action_id] = f"{how}. {summary}" if summary else f"{how}."
        return result

    def _changed(self) -> None:
        if self.on_change is not None:
            self.on_change()
