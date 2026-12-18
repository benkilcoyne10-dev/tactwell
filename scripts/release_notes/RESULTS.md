# D13-12 results

## Test command

    python -B notes015.py check
    python -B -m unittest discover -s tests

## Before (tests alone, without the package)

    ModuleNotFoundError: No module named 'notes015'
    Ran 1 test, FAILED (errors=1)

## After

    10 lines, 8 PR titles: 0 problem(s)
    Ran 12 tests
    OK
    (Python 3.11, 3.12, 3.13 on Linux.)

Changed while building: one test failed on Python 3.12 only, now and then: the "Used in" column of SOURCES.md came out in a random order. It now keeps reading order (checked under 6 hash seeds). The PR #48 row in SOURCES.md first sat inside a NAME block, which breaks a Markdown table; the title now shows {APP} there instead, so the name appears only in NOTES-0.1.5.md.

## Verified / Not verified

See README.md.
