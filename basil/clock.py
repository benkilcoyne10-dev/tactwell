"""A controllable clock so the simulator can run scenarios like "2 AM" on demand."""
from __future__ import annotations

from datetime import datetime, time, timedelta, tzinfo
from zoneinfo import ZoneInfo


def last_weekly(now: datetime, weekday: int, hour: int, minute: int) -> datetime:
    """The latest ``weekday`` (Monday is 0) at that time that is not after ``now``."""
    slot = (now - timedelta(days=(now.weekday() - weekday) % 7)).replace(hour=hour, minute=minute, second=0,
                                                                         microsecond=0)
    return slot if slot <= now else slot - timedelta(days=7)


class Clock:
    def __init__(self, timezone: str = "") -> None:
        self.tz: tzinfo | None = ZoneInfo(timezone) if timezone else None
        self._offset = timedelta(0)
        self._frozen: datetime | None = None

    def _real_now(self) -> datetime:
        now = datetime.now(self.tz) if self.tz else datetime.now().astimezone()
        return now

    def now(self) -> datetime:
        base = self._frozen if self._frozen is not None else self._real_now()
        return base + self._offset

    def freeze(self, moment: datetime) -> None:
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=self._real_now().tzinfo)
        self._frozen = moment
        self._offset = timedelta(0)

    def advance(self, delta: timedelta) -> None:
        if self._frozen is not None:
            self._frozen += delta
        else:
            self._offset += delta

    def set_time_of_day(self, value: str | time) -> datetime:
        """Shift the clock so that it reads ``value`` (``HH:MM``) today, then keeps ticking."""
        if isinstance(value, str):
            hours, minutes = value.split(":")[:2]
            value = time(int(hours), int(minutes))
        current = self.now()
        target = current.replace(hour=value.hour, minute=value.minute, second=0, microsecond=0)
        if self._frozen is not None:
            self._frozen = target - self._offset
        else:
            self._offset += target - current
        return self.now()

    def reset(self) -> None:
        self._offset = timedelta(0)
        self._frozen = None

    @property
    def simulated(self) -> bool:
        return self._frozen is not None or self._offset != timedelta(0)

    def is_night(self, start: int = 22, end: int = 6) -> bool:
        hour = self.now().hour
        return hour >= start or hour < end
