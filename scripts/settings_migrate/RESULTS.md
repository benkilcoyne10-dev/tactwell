# dec11-14-24-settings results

## Test command

    python -B -m unittest discover -s tests

## Before (tests alone, without the package)

    ImportError: Failed to import test module: test_settings
    Ran 1 test in 0.000s
    FAILED (errors=1)

## After

    Ran 18 tests
    OK
    (Python 3.11, 3.12, 3.13 on Linux.)

## Verified / Not verified

See README.md.
