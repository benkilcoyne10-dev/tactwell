"""US Central time, quiet hours, reminders and ramps, done by hand so it runs the same on Windows.

Standard library only. It does not use zoneinfo, because on Windows Python has no time zone data unless the
tzdata package is installed. The US rules since 2007 are short enough to write down:
  - daylight time starts the second Sunday of March at 2:00 AM local (8:00 UTC): clocks jump to 3:00 AM
  - daylight time ends the first Sunday of November at 2:00 AM local daylight (7:00 UTC): clocks go back to 1:00 AM
Central standard time is UTC-6, Central daylight time is UTC-5.

All instants are naive datetimes in UTC. All wall times are naive datetimes in Central time.

The three choices this file makes (see README "Rules"):
  1. A wall time that does not exist (2:00 to 2:59 AM on the March day) happens at the jump, 3:00 AM CDT.
  2. A wall time that happens twice (1:00 to 1:59 AM on the November day): reminders and ramps use the first one.
  3. Quiet hours are one window per night, from the first moment the clock shows the start time to the last
     moment it shows the end time. So the window covers the repeated hour once, and never flickers.
"""
import datetime as dt

STD = dt.timedelta(hours=-6)
DAY = dt.timedelta(hours=-5)
H1 = dt.timedelta(hours=1)


def _nth_sunday(year, month, n):
    d = dt.date(year, month, 1)
    d += dt.timedelta(days=(6 - d.weekday()) % 7)
    return d + dt.timedelta(weeks=n - 1)


def dst_bounds(year):
    """(start, end) of daylight time in UTC for a year from 2007 on."""
    if year < 2007:
        raise ValueError("rules before 2007 are not covered")
    s = _nth_sunday(year, 3, 2)
    e = _nth_sunday(year, 11, 1)
    return dt.datetime(s.year, s.month, s.day, 8), dt.datetime(e.year, e.month, e.day, 7)


def offset_at(utc):
    s, e = dst_bounds(utc.year)
    return DAY if s <= utc < e else STD


def to_local(utc):
    """Wall time, and the abbreviation in use."""
    off = offset_at(utc)
    return utc + off, ("CDT" if off == DAY else "CST")


def kind(local):
    """'normal', 'gap' (never shown on the clock) or 'twice' (shown twice)."""
    s, e = dst_bounds(local.year)
    gap_start = s + STD                    # 2:00 AM wall time
    twice_start = e + DAY - H1              # 1:00 AM wall time
    if gap_start <= local < gap_start + H1:
        return "gap"
    if twice_start <= local < twice_start + H1:
        return "twice"
    return "normal"


def to_utc(local, which="first"):
    """The instant a wall time happens. Gap: the jump itself. Twice: 'first' (CDT) or 'last' (CST)."""
    k = kind(local)
    if k == "gap":
        return dst_bounds(local.year)[0]
    if k == "twice":
        return local - (DAY if which == "first" else STD)
    for off in (DAY, STD):
        u = local - off
        if offset_at(u) == off:
            return u
    raise AssertionError("unreachable")


def hhmm(s):
    h, m = s.split(":")
    t = dt.time(int(h), int(m))
    return t


def at(day, s, which="first"):
    """Instant a wall time 'HH:MM' happens on a local date."""
    return to_utc(dt.datetime.combine(day, hhmm(s)), which)


def quiet_window(night, start, end):
    """Quiet hours for the night that begins on local date `night`, as (start_utc, end_utc).

    start == end means quiet hours are off: returns None. If end <= start the window crosses midnight.
    """
    if start == end:
        return None
    a = at(night, start, "first")
    end_day = night if hhmm(end) > hhmm(start) else night + dt.timedelta(days=1)
    b = at(end_day, end, "last")
    return a, b


def is_quiet(utc, start, end):
    if start == end:
        return False
    local, _ = to_local(utc)
    for back in (0, 1):
        w = quiet_window(local.date() - dt.timedelta(days=back), start, end)
        if w[0] <= utc < w[1]:
            return True
    return False


def next_fire(after, daily):
    """Next instant strictly after `after` (UTC) that a daily reminder at wall time `daily` fires."""
    local, _ = to_local(after)
    d = local.date() - dt.timedelta(days=1)
    while True:
        t = at(d, daily, "first")
        if t > after:
            return t
        d += dt.timedelta(days=1)


def ramp_level(utc, day, end, minutes):
    """Percent (0 to 100, whole number) of a ramp that reaches 100 at wall time `end` on local date `day`.

    The ramp lasts `minutes` of real time, so it never stretches or shrinks across a clock change.
    """
    stop = at(day, end, "first")
    begin = stop - dt.timedelta(minutes=minutes)
    if utc <= begin:
        return 0
    if utc >= stop:
        return 100
    return int((utc - begin).total_seconds() * 100 // (minutes * 60))


def iso(u):
    return u.strftime("%Y-%m-%dT%H:%MZ")


def parse(s):
    return dt.datetime.strptime(s, "%Y-%m-%dT%H:%MZ")


# String API used by check_impl.py: plug any implementation in by giving these four functions.
def api_to_local(utc_s):
    local, abbr = to_local(parse(utc_s))
    return local.strftime("%Y-%m-%dT%H:%M") + " " + abbr


def api_is_quiet(utc_s, start, end):
    return is_quiet(parse(utc_s), start, end)


def api_next_fire(after_s, daily):
    return iso(next_fire(parse(after_s), daily))


def api_ramp_level(utc_s, day_s, end, minutes):
    return ramp_level(parse(utc_s), dt.date.fromisoformat(day_s), end, minutes)
