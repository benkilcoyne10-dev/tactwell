# D12-22 results

## Test command

    python -m unittest discover -s tests

## Before (tests alone, without the package)

    ImportError: Failed to import test module: test_dst
    ModuleNotFoundError: No module named 'check_impl'

## After

    Ran 15 tests
    OK
    (Python 3.11, 3.12, 3.13 on Linux.)

    $ PYTHONTZPATH=/nonexistent python -m unittest discover -s tests
    Ran 15 tests
    OK (skipped=2)        <- the two zoneinfo cross-checks, as on Windows without tzdata

    $ python check_impl.py
    to_local: 15 pass, 0 fail
    quiet: 324 pass, 0 fail
    next_fire: 63 pass, 0 fail
    ramp: 150 pass, 0 fail
    all vectors pass

    $ python check_impl.py tests/naive_impl.py
    quiet: 321 pass, 3 fail      (23:00-01:30 switches off at 1:45 CDT on the November night)
    next_fire: 48 pass, 15 fail  (uses today's offset for tomorrow: 07:00 fires at 08:00 or 06:00 on change days)
    ramp: skipped
    18 vectors fail

## Verified / Not verified

See README.md.
