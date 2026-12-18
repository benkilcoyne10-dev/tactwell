# D12-22 Time and DST pack

Test vectors for quiet hours that cross midnight, a 9 PM bedtime, daily reminders and light ramps
across the March and November clock changes in US Central time, for 2026 to 2028.
Standard library only. Synthetic times only.

## Files

- `vectors.json`: 618 vectors. Each has the inputs, the expected answer and a `why` line.
  - `bounds`: the change instants for each year (2026: Mar 8 08:00 UTC, Nov 1 07:00 UTC).
  - `to_local`: UTC to Central wall time around each change.
  - `quiet`: is it quiet hours at this instant, for 7 windows (22:00-07:00, 21:00-06:30, 23:00-01:30,
    01:00-03:00, 02:30-05:00, 09:00-17:00, and 07:00-07:00 which means off) on the nights before each change
    and an ordinary night a week later. Probes sit one minute before and on each edge, and in the middle.
  - `night_length`: real minutes of each quiet window (22:00-07:00 is 480 in March, 600 in November, 540 otherwise).
  - `next_fire`: next firing of daily reminders at 21:00 (bedtime), 20:30 (wind-down), 07:00, 02:30 and 01:30,
    with the gap in hours to the one after (23, 24 or 25).
  - `ramp`: percent of a ramp at points along it, for a 30-minute wake ramp ending 06:30, a 30-minute bedtime dim
    ending 21:00, and ramps ending 02:30, 01:30 and 03:15 on both change days.
- `dst.py`: the reference. It writes the US rules out by hand instead of using `zoneinfo`.
- `make_vectors.py`: rebuilds `vectors.json` from `dst.py`; `--check` says whether the file is current.
- `check_impl.py`: runs the vectors against any module that has the four `api_*` functions listed at its top.
- `tests/naive_impl.py`: a deliberately wrong implementation (wall-clock math), to show what the vectors catch.

## Rules the vectors encode

These are choices. They are Not verified against what the app does today; if the app chooses differently,
change `dst.py`, run `make_vectors.py` and the tests will show every vector that moved.

1. A wall time that never happens (2:00 to 2:59 AM on the March day) happens at the jump, 3:00 AM CDT.
2. A wall time that happens twice (1:00 to 1:59 AM on the November day): reminders and ramps use the first one,
   so a 1:30 reminder fires once that night.
3. Quiet hours are one window per night, from the first time the clock shows the start to the last time it
   shows the end. A 23:00-01:30 window stays quiet through both 1:00-1:30 passes and the CDT 1:30-1:59 between
   them, instead of switching off and on.
4. A ramp lasts its minutes of real time and reaches 100 at its end time.

## Use

    python make_vectors.py --check
    python check_impl.py                       # reference: all vectors pass
    python check_impl.py path/to/your_module.py
    python -m unittest discover -s tests

To check app code, write a small module with `api_to_local`, `api_is_quiet`, `api_next_fire` and
`api_ramp_level` that calls into it, and run `check_impl.py` on that module. Missing functions are skipped.

## Windows note

Python's `zoneinfo` has no time zone data on Windows unless the `tzdata` package is installed, so
`ZoneInfo("America/Chicago")` fails there. This box shows the same thing with the system data hidden
(`PYTHONTZPATH=/nonexistent`): `dst.py` still works and the two `zoneinfo` cross-check tests skip.
Any app code that uses `zoneinfo` needs `tzdata` shipped with it, or code like `dst.py`.

## Verified / Not verified

Verified (Linux, Python 3.11, 3.12, 3.13):
- Change instants for 2026, 2027 and 2028 match values worked out by hand from the US rules.
- `dst.to_local` matches the system's America/Chicago data every hour from 2026 to 2028 and every
  15 minutes for 30 hours around each change.
- The reference passes all vectors; `vectors.json` matches what `make_vectors.py` writes.
- The naive implementation fails 3 quiet-hours vectors and 15 reminder vectors.

Not verified:
- Windows (no Windows machine here). The no-tzdata path was only simulated on Linux.
- That the app's quiet hours, reminders or ramps follow the four rules above. No app code was run.
- Rules before 2007 or a future change to US daylight time law.
