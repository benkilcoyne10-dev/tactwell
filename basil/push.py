"""Phone notifications (Web Push), so alerts and "when I leave" reminders reach you with the app closed.

Standard Web Push: the HUD (installed on the phone) subscribes with Basil's VAPID public key;
Basil sends each notification encrypted end to end, through the browser's push service
(Google's, for Chrome on Android). The push service sees only that a message was sent, not
what it says. Keys live in data/push_vapid.json; subscriptions in the settings table.
Which kinds of notification are pushed is a short allow-list; quiet hours apply unless urgent.
"""
from __future__ import annotations

import asyncio
import base64
import json
import re
import logging
import time
from pathlib import Path
from typing import Any
from urllib.parse import quote

from .atomic import write_text
from .brand import INTERNAL, assistant, said
from .feedback import ISSUES_URL  # Apple refuses a push whose contact is no real address (iPhone)

log = logging.getLogger(__name__)

# heads_up (airport time, snow before a drive, an event about to start) and the evening look-ahead
# matter most when you're away from the PC, so they reach the phone too. "simulator" never does.
PUSH_KINDS = {"reminder", "anomaly", "presence", "budget", "scout", "checkin", "heads_up", "evening", "note",
              "flight", "focus",  # the one "while you were flying / focused" summary afterwards
              "fresh_start",  # the once-a-day next move, with a "Done" button
              "station",  # a wall tablet low on battery or offline
              "power",  # Basil's own laptop low on battery, or unplugged before the overnight builds
              "watch",  # the email the user asked Basil to watch for has arrived
              "deal",  # a staff hunt found something worth his yes (quiet rounds never push)
              "flight_change",  # a gate change, delay or cancellation on a leg he's flying today
              "security",  # Garlic's sweep found something new and bad, or the lock gate proof failed
              "claude",  # Claude Code finished (or needs the user for) a request he handed over through Basil
              "liberty", "suggestion",  # something Basil did on his own (with Undo), or asks to do
              "burst"}  # several notices that landed together, folded into one line (only if one would push)
SUBS_KEY = "push.subscriptions"
# offline mode: while the internet is down a push can't leave the PC, so phone notices are held here
# and go out when "net.back" fires: one as it was, several folded into one "while the internet was out" line
OFFLINE_KEY = "push.offline_queue"
OFFLINE_KEEP = 20
OFFLINE_MAX_AGE_S = 12 * 3600  # older than this and it isn't news any more
QUIET_KEY = "push.quiet_queue"
WAIT_OUT_QUIET = {"deal", "watch", "security"}  # found once: held over quiet hours, a flight or focus, then sent
QUIET_MAX_AGE_S = 24 * 3600
# Tapping a notification opens the screen it's about (HUD tab names and section shortcuts).
OWN_TAG = {"reminder", "anomaly", "security"}  # each one is its own news: never replaced by the next on the phone
OPENS = {"checkin": "Inbox", "reminder": "Open loops", "scout": "Tasks", "anomaly": "Home", "presence": "Home",
         "budget": "Basil", "heads_up": "Today", "evening": "Today", "note": "Today", "flight": "Today", "focus": "Today",
         "fresh_start": "Today", "power": "Basil", "watch": "Inbox", "deal": "Basil", "flight_change": "Today",
         "security": "Basil", "claude": "Roadmap", "liberty": "Today", "suggestion": "Today"}


class PushService:
    def __init__(self, db: Any, data_dir: Path, contact: str = ISSUES_URL.removesuffix("/issues/new")) -> None:
        self.db = db
        self.key_file = Path(data_dir) / "push_vapid.json"
        self.contact = contact
        self._vapid: Any = None
        try:  # when a push last reached a phone (kept across restarts, for the service map)
            self.last_ok: float | None = float(db.get_setting("push.last_ok", "") or 0) or None
        except (ValueError, TypeError, AttributeError):
            self.last_ok = None
        self.last_error, self.last_error_at = "", 0.0
        from .push_actions import ActionTokens

        self.tokens = ActionTokens(db)  # one-time tokens behind "Done" / "Snooze" buttons
        self.offline_fn: Any = None  # True while the internet is confirmed down (offline mode, set by the app)
        self.time_fn: Any = time.time
        self._flush_lock = asyncio.Lock()

    # ------------------------------------------------------------------ keys
    def _keys(self) -> dict[str, str]:
        if self.key_file.is_file():
            return json.loads(self.key_file.read_text(encoding="utf-8"))
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import ec

        key = ec.generate_private_key(ec.SECP256R1())
        private_pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                        serialization.NoEncryption()).decode()
        raw = key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
        keys = {"private_pem": private_pem, "public": base64.urlsafe_b64encode(raw).rstrip(b"=").decode()}
        self.key_file.parent.mkdir(parents=True, exist_ok=True)
        write_text(self.key_file, json.dumps(keys))
        return keys

    def public_key(self) -> str:
        return self._keys()["public"]

    # ------------------------------------------------------------------ subscriptions
    def subscriptions(self) -> list[dict[str, Any]]:
        return list(json.loads(self.db.get_setting(SUBS_KEY, "[]") or "[]"))

    def subscribe(self, sub: dict[str, Any], label: str = "", device: str = "") -> int:
        endpoint = str(sub.get("endpoint", ""))
        if not endpoint.startswith("https://") or "keys" not in sub:
            raise ValueError("not a push subscription")
        subs = [s for s in self.subscriptions() if s["sub"].get("endpoint") != endpoint]
        subs.append({"sub": {"endpoint": endpoint, "keys": sub["keys"]}, "label": label[:60],
                     **({"device": device} if device else {})})
        self.db.set_setting(SUBS_KEY, json.dumps(subs))
        return len(subs)

    def drop_device(self, device: str) -> int:
        """Stop notifying a device whose key was revoked. Returns how many subscriptions are left."""
        subs = [s for s in self.subscriptions() if s.get("device") != device]
        self.db.set_setting(SUBS_KEY, json.dumps(subs))
        return len(subs)

    def unsubscribe(self, endpoint: str) -> int:
        subs = [s for s in self.subscriptions() if s["sub"].get("endpoint") != endpoint]
        self.db.set_setting(SUBS_KEY, json.dumps(subs))
        return len(subs)

    # ------------------------------------------------------------------ sending
    def _send_one(self, sub: dict[str, Any], payload: str, ttl: int = 3600) -> int:
        from pywebpush import WebPushException, webpush

        keys = self._keys()
        try:
            webpush(subscription_info=sub, data=payload, vapid_private_key=_pem_to_vapid(keys["private_pem"]),
                    vapid_claims={"sub": self.contact}, ttl=ttl, timeout=10)
            return 201
        except WebPushException as exc:
            status = getattr(getattr(exc, "response", None), "status_code", 0) or 0
            log.warning("push failed (%s): %s", status, str(exc)[:200])
            return int(status)

    async def send(self, title: str, body: str, tag: str = "basil", url: str = "/", play_url: str = "",
                   buttons: list[dict[str, str]] | None = None, ttl: int = 3600, expires_in: float = 0,
                   silent: bool = False, labels: tuple[str, ...] = ()) -> int:
        """``play_url`` adds a "Play" button to the notification that opens that URL (the briefing episode);
        ``buttons`` are one-tap actions (see push_actions.buttons_for); ``silent`` shows it without a sound."""
        subs = self.subscriptions()
        if labels:  # only these kinds of device ("Android phone"), never the shared screens
            subs = [s for s in subs if s.get("label") in labels]
        if not subs:
            return 0
        data = push_payload(assistant() if title == INTERNAL else said(title), said(body), tag, url, play_url, said(buttons),
                            silent=silent)
        if expires_in > 0:
            data["expires_in"] = int(expires_in)  # the phone closes it when the request runs out
        badge = getattr(self, "badge_fn", None)
        if badge is not None:  # the app icon's number rides along, so it's right with the app closed
            try:
                data["badge"] = int(badge())
            except Exception:  # noqa: BLE001
                log.debug("badge count failed", exc_info=True)
        payload = json.dumps(data, ensure_ascii=False)  # an emoji as \ud83d\ude42 is 12 bytes: 400 of them passed 4 KB
        sent, unanswered = 0, False
        for item in subs:
            try:
                status = await asyncio.to_thread(self._send_one, item["sub"], payload, max(30, int(ttl)))
            except Exception as exc:  # noqa: BLE001 - a network error on one phone never stops the others being tried
                # the kind only: the error's own text carries the phone's push address (security review, SR20)
                log.warning("push failed to reach the push service (%s)", type(exc).__name__)
                status = 0
            unanswered = unanswered or status == 0
            if status in (404, 410):  # the phone unsubscribed or reinstalled: forget it
                self.unsubscribe(item["sub"]["endpoint"])
            elif 200 <= status < 300:
                sent += 1
        # for the service map on Systems: when a push last reached a phone, and the last failure
        if sent:
            self.last_ok = time.time()
            self.db.set_setting("push.last_ok", str(self.last_ok))
        elif status not in (404, 410):
            self.last_error, self.last_error_at = f"push service answered {status or 'nothing'}", time.time()
        self.unreached = not sent and unanswered  # the line, not the phone: worth sending later
        return sent

    async def on_notification(self, event: Any) -> None:
        data = event.data or {}
        kind = str(data.get("kind", ""))
        waits = bool(data.get("held_for_quiet") and not data.get("urgent"))
        if kind not in PUSH_KINDS or data.get("manual") or data.get("no_push") or (waits and kind not in WAIT_OUT_QUIET):
            return  # a manual check-in is answered on the screen the user asked from; don't buzz his phone too
        if data.get("cooled"):
            return  # a kind the user keeps marking "not useful", inside its stretched wait
        if kind == "burst" and not set(data.get("folded_kinds") or []) & (PUSH_KINDS - {"burst"}):
            return  # nothing in the burst would have reached the phone on its own
        titles = {"reminder": "Reminder", "anomaly": "House alert", "presence": "Basil", "budget": "Basil",
                  "scout": "GitHub scout", "checkin": "Check-in", "heads_up": "Heads up", "evening": "Tomorrow",
                  "note": "Basil", "fresh_start": "Next step", "power": "Basil's laptop", "watch": "It's here",
                  "deal": "Deal found", "flight_change": "Flight change", "security": "Security",
                  "claude": "Claude Code", "liberty": "Basil did this", "suggestion": "Basil asks"}
        if waits:
            self._hold(titles.get(kind, "Basil"), str(data.get("text", "")), kind, QUIET_KEY)
            return
        if self._offline():  # the line is down: hold it and send it when the internet is back
            self._hold(titles.get(kind, "Basil"), str(data.get("text", "")), kind)
            return
        try:
            extra: dict[str, Any] = {}
            if self.subscriptions() and isinstance(data.get("ref"), dict):  # mint tokens only when a phone listens
                from .push_actions import buttons_for

                buttons = buttons_for(kind, data["ref"], self.tokens)
                if buttons:
                    extra["buttons"] = buttons
            # a phone shows one notification per tag, so a newer one with the same tag replaces the last: two
            # reminders due at 9, or a leak alert after a door alert, each keep their own
            tag = f"basil-{kind}" + (f"-{data['id']}" if kind in OWN_TAG and data.get("id") is not None else "")
            sent = await self.send(titles.get(kind, "Basil"), str(data.get("text", "")), tag=tag,
                                   url=f"/?tab={quote(OPENS.get(kind, 'Today'))}", **extra)
            if not sent and getattr(self, "unreached", False):  # an outage netwatch hasn't noticed yet
                self._hold(titles.get(kind, "Basil"), str(data.get("text", "")), kind)
        except Exception:  # noqa: BLE001  (a push problem must never break notifications)
            log.exception("sending a push notification failed")

    # ------------------------------------------------------------------ offline mode: hold, then send when back
    def _offline(self) -> bool:
        try:
            return bool(self.offline_fn and self.offline_fn())
        except Exception:  # noqa: BLE001  (a broken check never holds a notice)
            return False

    quiet_fn: Any = None  # () -> bool, set by the app: is it still quiet hours, a flight or a focus block?

    def held(self, key: str = OFFLINE_KEY) -> list[dict[str, Any]]:
        try:
            rows = json.loads(self.db.get_setting(key, "[]") or "[]")
        except (ValueError, TypeError):
            return []
        return rows if isinstance(rows, list) else []

    def _hold(self, title: str, text: str, kind: str, key: str = OFFLINE_KEY) -> None:
        if not text.strip() or not self.subscriptions():
            return  # no phone listens: nothing to send later either
        rows = [r for r in self.held(key) if r.get("text") != text]  # the same notice twice is held once
        rows.append({"title": title, "text": text, "kind": kind, "at": self.time_fn()})
        self.db.set_setting(key, json.dumps(rows[-OFFLINE_KEEP:]))

    def held_line(self) -> str:
        """For "is the internet down?": what's waiting to reach the phone."""
        n = len(self.held())
        if not n:
            return ""
        return (f"{'One phone notice is' if n == 1 else f'{n} phone notices are'} waiting; "
                f"I'll send {'it' if n == 1 else 'them'} when we're back online.")

    async def send_waiting(self) -> None:
        """Whatever is waiting for the internet or for quiet to end; called after each good internet check."""
        await self.flush_held()
        await self.flush_quiet()

    async def flush_quiet(self) -> int:
        if self.quiet_fn is None or self.quiet_fn():
            return 0
        return await self._flush(QUIET_KEY, QUIET_MAX_AGE_S, "While it was quiet")

    async def flush_held(self) -> int:
        """Send what was held while the line was down. Anything older than 12 h is dropped as no longer news."""
        return await self._flush(OFFLINE_KEY, OFFLINE_MAX_AGE_S, "While the internet was out")

    async def _flush(self, key: str, max_age: float, heading: str) -> int:
        async with self._flush_lock:  # a second "back" waits, so nothing is sent twice
            now = self.time_fn()
            held = self.held(key)
            rows = [r for r in held if now - float(r.get("at") or 0) <= max_age]
            if rows != held:
                self.db.set_setting(key, json.dumps(rows))
            if not rows:
                return 0
            sent = await self._send_held(rows, heading)
            if sent:  # cleared only once a phone accepted them; anything held meanwhile stays
                self.db.set_setting(key, json.dumps([r for r in self.held(key) if r not in rows]))
            return sent

    async def _send_held(self, rows: list[dict[str, Any]], heading: str) -> int:
        if len(rows) == 1:
            r = rows[0]
            kind = str(r.get("kind") or "note")
            return await self.send(str(r.get("title") or "Basil"), str(r.get("text") or ""), tag=f"basil-{kind}",
                                   url=f"/?tab={quote(OPENS.get(kind, 'Today'))}")
        body = " · ".join(str(r.get("text") or "").strip() for r in rows)
        if len(body) > 480:
            body = body[:477].rstrip() + "…"
        return await self.send(f"{heading} ({len(rows)})", body, tag="basil-offline",
                               url="/?tab=Today", silent=True)

    async def on_net_back(self, event: Any) -> None:
        try:
            await self.flush_held()
        except Exception:  # noqa: BLE001
            log.exception("sending the notices held while offline failed")


    async def confirm_request(self, action: dict[str, Any], ttl_left: float, cancel_token: str = "") -> int:
        """A pending unlock/open reaches the phone: Approve opens the HUD's confirm sheet (where the gate and
        the PIN apply as always); Not now cancels it right from the notification. Nothing here can confirm."""
        from .push_actions import ACT_PATH

        aid = str(action.get("id", ""))
        if not CONFIRM_URL.fullmatch(f"/?confirm={aid}") or ttl_left <= 5:
            return 0
        buttons = [{"action": "confirm", "title": "Approve…", "url": f"/?confirm={aid}"}]
        if cancel_token:
            buttons.append({"action": "cancel", "title": "Not now", "url": ACT_PATH + cancel_token})
        mins = max(1, round(ttl_left / 60))
        return await self.send("Confirm?", f"{action.get('description', 'A request')}. Waiting for your yes for "
                               f"{mins} min; nothing happens until you confirm in Basil.",
                               tag=f"basil-confirm-{aid}", url=f"/?confirm={aid}", buttons=buttons,
                               ttl=int(ttl_left), expires_in=ttl_left)


CONFIRM_URL = re.compile(r"/\?confirm=[0-9a-f]{1,16}")


def push_payload(title: str, body: str, tag: str = "basil", url: str = "/", play_url: str = "",
                 buttons: list[dict[str, str]] | None = None, silent: bool = False) -> dict[str, Any]:
    """What the service worker shows. Only same-origin paths are allowed as URLs, and button URLs only on the
    one-time action route (so a payload can never point a button at anything else). ``silent`` shows it
    without a sound or buzz (a landing brief after midnight)."""
    from .push_actions import ACT_PATH

    data: dict[str, Any] = {"title": title, "body": _cut(body, 400), "tag": tag, "url": url if url.startswith("/") else "/"}
    if silent:
        data["silent"] = True
    if play_url.startswith("/"):
        data["play_url"] = play_url
        data["actions"] = [{"action": "play", "title": said("▶ Play in Basil's voice")}]
    acts = {b["action"]: b["url"] for b in (buttons or [])
            if str(b.get("url", "")).startswith(ACT_PATH) and b.get("action") and b["action"] != "play"}
    # a button may also just open the HUD on a confirm sheet, never anything else
    opens = {b["action"]: b["url"] for b in (buttons or [])
             if CONFIRM_URL.fullmatch(str(b.get("url", ""))) and b.get("action") and b["action"] not in acts}
    if acts or opens:  # "later" (Not now) has no address: it only closes the notification
        data["actions"] = (data.get("actions", []) + [{"action": b["action"], "title": b["title"]} for b in buttons or []
                                                      if b.get("action") in {*acts, *opens, "later"}])[:2]
    if acts:
        data["acts"] = acts
    if opens:
        data["opens"] = opens
    return data


def _cut(text: str, most: int) -> str:
    """At most ``most`` characters, cut at a word and ended with "…" so the phone shows it was cut (D15-10)."""
    if len(text) <= most:
        return text
    head = text[:most - 1]
    word = head.rsplit(" ", 1)[0] if " " in head[-40:] else head
    return word.rstrip(" ·,;:") + "…"


def _pem_to_vapid(pem: str) -> str:
    """pywebpush takes the raw private key as base64url; convert from our PEM."""
    from cryptography.hazmat.primitives import serialization

    key = serialization.load_pem_private_key(pem.encode(), password=None)
    value = key.private_numbers().private_value  # type: ignore[union-attr]
    return base64.urlsafe_b64encode(value.to_bytes(32, "big")).rstrip(b"=").decode()


def _cut(text: str, most: int) -> str:
    """At most ``most`` characters, cut at a word and ended with "…" so the phone shows it was cut (D15-10)."""
    if len(text) <= most:
        return text
    head = text[:most - 1]
    word = head.rsplit(" ", 1)[0] if " " in head[-40:] else head
    return word.rstrip(" ·,;:") + "…"
