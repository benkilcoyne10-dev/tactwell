""""Is it safe to restart the PC?" says what the next hour holds."""

import json
import time
from datetime import timedelta

from basil.app import BasilApp


async def test_restart_safe(settings, fake_client, clock, tmp_path) -> None:  # type: ignore[no-untyped-def]
    app = BasilApp(settings, client=fake_client, clock=clock, background=False)
    app.restartsafe.lock = tmp_path / "overnight.lock"
    ask = app.instant.answer
    assert await ask("is it safe to restart the PC?", True) == \
        "Yes. Nothing is due in the next hour and no run is working."
    app.reminders.add("take the bread out", clock.now() + timedelta(minutes=20))
    app.restartsafe.lock.write_text(json.dumps({"since": time.time()}), encoding="utf-8")
    said = await ask("can I reboot the computer now", True)
    assert said is not None and said.startswith("I'd wait: a reminder or timer is due within the hour")
    assert "bread" not in said and "build run" in said
    assert await ask("is it safe to restart the PC", False) is None
    assert await ask("is it safe to restart the furnace", True) is None
