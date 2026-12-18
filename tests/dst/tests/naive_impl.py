"""A deliberately wrong implementation, the kind of bug these vectors exist to catch.

It does the math on wall-clock times: it treats every day as 24 hours and uses whatever offset
is in force at the moment it is asked, so a night that crosses a clock change comes out wrong.
"""
import datetime as dt
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import dst  # noqa: E402

api_to_local = dst.api_to_local


def api_is_quiet(utc_s, start, end):
    local = dst.parse(utc_s) + dst.offset_at(dst.parse(utc_s))
    t = local.time()
    s, e = dst.hhmm(start), dst.hhmm(end)
    if s == e:
        return False
    return s <= t < e if s < e else (t >= s or t < e)


def api_next_fire(after_s, daily):
    after = dst.parse(after_s)
    off = dst.offset_at(after)
    local = after + off
    t = dt.datetime.combine(local.date(), dst.hhmm(daily))
    if t <= local:
        t += dt.timedelta(days=1)
    return dst.iso(t - off)          # bug: uses today's offset for tomorrow
