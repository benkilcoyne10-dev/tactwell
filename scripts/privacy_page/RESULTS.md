# D13-1 results

## Test command

    python -m unittest discover -s tests

## Before (tests alone, without the package)

    ImportError: Failed to import test module: test_fix
    ModuleNotFoundError: No module named 'layout_check'

    $ python layout_check.py <D12-18>/CHECK.md        (the page as shipped in D12-18)
    ... missing data/chat, where the D12-2 layout keeps this data now
    11 problems

## After

    Ran 17 tests
    OK
    (Python 3.11, 3.12, 3.13 on Linux.)

    $ python layout_check.py fix/privacy-page/data/data-map.json fix/delete/data-map.json fix/privacy-page/CHECK.md fix/delete/PRIVACY-DATA-MAP.md
    all paths match the D12-2 layout

## Verified / Not verified

See README.md.
