"""A controllable clock so the simulator can run scenarios like "2 AM" on demand."""
from __future__ import annotations

from datetime import datetime, time, timedelta, timezone, tzinfo
from zoneinfo import ZoneInfo


def last_weekly(now: datetime, weekday: int, hour: int, minute: int) -> datetime:
    """The latest ``weekday`` (Monday is 0) at that time that is not after ``now``."""
    slot = (now - timedelta(days=(now.weekday() - weekday) % 7)).replace(hour=hour, minute=minute, second=0,
                                                                         microsecond=0)
    return slot if slot <= now else slot - timedelta(days=7)


class PcZone(tzinfo):
    """This PC's own zone, clock changes included. ``datetime.now().astimezone()`` carries only today's offset, so
    a date on the other side of a change came out an hour off."""

    def _real(self, wall: datetime | None) -> datetime:
        try:
            return (wall or datetime.now()).replace(tzinfo=None).astimezone()
        except (OSError, OverflowError, ValueError):  # Windows can't tell for dates before 1970
            return datetime.now().astimezone()

    def utcoffset(self, dt: datetime | None) -> timedelta | None:
        return self._real(dt).utcoffset()

    def tzname(self, dt: datetime | None) -> str | None:
        return self._real(dt).tzname()

    def dst(self, dt: datetime | None) -> timedelta | None:
        return None

    def fromutc(self, dt: datetime) -> datetime:
        utc = dt.replace(tzinfo=timezone.utc)
        try:
            local = utc.astimezone()
        except (OSError, OverflowError, ValueError):
            local = utc.astimezone(datetime.now().astimezone().tzinfo)
        here = local.replace(tzinfo=self, fold=0)
        return here if here.utcoffset() == local.utcoffset() else here.replace(fold=1)  # the hour that comes twice


PC_ZONE = PcZone()


class Clock:
    def __init__(self, timezone: str = "") -> None:
        self.tz: tzinfo | None = ZoneInfo(timezone) if timezone else None
        self._offset = timedelta(0)
        self._frozen: datetime | None = None

    def _real_now(self) -> datetime:
        return datetime.now(self.tz or PC_ZONE)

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


def container_time_zone_note(timezone: str, env: dict[str, str] | None = None,
                             in_container: bool | None = None) -> str:
    """What to tell a Docker user whose clock fell back to UTC: a container has no time zone of its own,
    so without BASIL_TIMEZONE (or TZ) every reminder and briefing would land hours off. Empty otherwise."""
    import os
    from pathlib import Path

    env = os.environ if env is None else env
    if in_container is None:
        in_container = Path("/.dockerenv").exists() or bool(env.get("container"))
    if not in_container or timezone or env.get("TZ"):
        return ""
    return ("No time zone is set in this container, so times are in UTC. Fill in the TIMEZONE line in .env "
            "(for example America/New_York) and run docker compose up -d --force-recreate.")
