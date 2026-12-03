"""A welcome-home surprise (the user, Nov 28 2026, leaving for Thanksgiving: "Make a surprise in basil for me when I get
home").

Armed once. The first sign he's home fires it, one time only: his Pixel connecting to this PC over Bluetooth,
presence turning "home", or his first touch on the HUD on this PC. Then:

1. Basil says a welcome through whatever this PC plays on (the Edifier D12 on his desk), short and warm;
2. if nothing is playing anywhere and it isn't quiet hours, the song he played most today starts on this PC at a
   gentle volume ("because you had it on repeat today");
3. "welcome.home" goes out on the bus for the HUD.

It never takes music away from his phone, never fires twice, and lapses on its own after two days.
"""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import date
from typing import Any

log = logging.getLogger(__name__)

KEY = "welcome.armed"
LAPSE_S = 2 * 86400
SETTLE_S = 600  # armed at least ten minutes before it can fire (never on the restart that armed it)


class WelcomeHome:
    def __init__(self, db: Any, clock: Any, say: Any, spotify: Any = None, bus: Any = None, quiet_fn: Any = None,
                 move_in: Any = None, built: Any = None, sleep_fn: Any = None) -> None:
        self.db, self.clock, self.say, self.spotify, self.bus = db, clock, say, spotify, bus
        self.quiet_fn = quiet_fn      # () -> True in quiet hours: no music then, and Basil speaks softly anyway
        self.move_in = move_in        # () -> the move-in date (or None)
        self.built = built            # () -> how many things Basil built while he was out
        self._sleep = sleep_fn or asyncio.sleep

    # ------------------------------------------------------------------ armed?
    def arm(self, left_at: str = "") -> dict[str, Any]:
        """Set it for his return; ``left_at`` ("2026-11-28T15:30") is when he left, to count what Basil built."""
        state = {"at": self.clock.now().timestamp(), "left_at": left_at}
        self.db.set_setting(KEY, json.dumps(state))
        return state

    def armed(self) -> dict[str, Any] | None:
        try:
            state = json.loads(self.db.get_setting(KEY, "") or "null")
        except ValueError:
            return None
        if not isinstance(state, dict) or self.clock.now().timestamp() - float(state.get("at") or 0) > LAPSE_S:
            return None
        return state

    # ------------------------------------------------------------------ the welcome
    def speech(self, song: dict[str, Any] | None) -> str:
        lines = ["Welcome home, the user. I hope Thanksgiving treated you well, and that someone else got stuck with the dishes."]
        try:
            n = int(self.built()) if self.built is not None else 0
        except Exception:  # noqa: BLE001
            n = 0
        if n:
            lines.append(f"I kept busy while you were out: {n} new things, from a ninety-day horizon on your Plan page "
                         "to keeping an eye on the internet for you. I'll show you around whenever you like.")
        try:
            moving = self.move_in() if self.move_in is not None else None
        except Exception:  # noqa: BLE001
            moving = None
        if isinstance(moving, date):
            days = (moving - self.clock.now().date()).days
            if days > 1:
                lines.append(f"{days} days until move-in.")
            elif days == 1:
                lines.append("Move-in is tomorrow.")
        if song:
            lines.append(f"And since you had it on repeat today, here's {song['title']}.")
        return " ".join(lines)

    async def arrived(self, how: str) -> bool:
        """The first sign he's home. Fires the surprise once; False when it isn't armed (or already went off)."""
        state = self.armed()
        now = self.clock.now().timestamp()
        if state is None or now - float(state.get("at") or 0) < SETTLE_S:
            return False
        self.db.set_setting(KEY, "")  # once, even if something below fails
        quiet = False
        try:
            quiet = bool(self.quiet_fn()) if self.quiet_fn is not None else False
        except Exception:  # noqa: BLE001
            pass
        song = None
        if self.spotify is not None and not quiet:
            try:
                song = await self.spotify.song_of_the_day()
            except Exception:  # noqa: BLE001
                log.debug("welcome: no song of the day", exc_info=True)
        text = self.speech(song)
        log.info("welcome home (%s)", how)
        try:
            await self.say(text)
        except Exception:  # noqa: BLE001
            log.warning("welcome: couldn't speak", exc_info=True)
        played = False
        if song and self.spotify is not None:
            await self._sleep(len(text.split()) / 2.6 + 1.5)  # the music after the words, not over them
            try:
                played = await self.spotify.play_on_pc(song["uri"], volume=40)
            except Exception:  # noqa: BLE001
                log.debug("welcome: the song didn't start", exc_info=True)
        if self.bus is not None:
            await self.bus.publish("welcome.home", {"how": how, "text": text, "song": song, "played": played})
        return True

    async def on_event(self, event: Any) -> None:
        """presence.changed → home, or his phone connecting over Bluetooth: he's back."""
        data = getattr(event, "data", None) or {}
        topic = getattr(event, "topic", "")
        if topic == "presence.changed" and data.get("state") == "home":
            await self.arrived("presence")
        elif topic == "bluetooth.changed" and any(d.get("kind") == "phone" and d.get("connected")
                                                  for d in data.get("devices") or []):
            await self.arrived("bluetooth")
