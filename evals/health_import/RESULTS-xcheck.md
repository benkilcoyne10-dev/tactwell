# Results: dec10-12-1-health-xcheck

## Test command

```
python3 -B -m unittest discover -s tests
```

## Before (tests copied alone, no package code)

```
ImportError: Failed to import test module: test_xcheck
ModuleNotFoundError: No module named 'make_same'
Ran 1 test in 0.000s
FAILED (errors=1)
```

## After

```
Ran 18 tests in 5.6s
OK (skipped=1)
```

The skipped test is the 500 MB run; it runs when `XCHECK_BIG_MB=500` is set. Passed on Python 3.11, 3.12 and 3.13 (see the ship log).

## Cross-check

| Importers | WHOOP times | Disagreements |
|---|---|---|
| Round 11 (orig) | UTC with Z | 41 (Apple 28, Garmin 9, WHOOP 4) |
| Round 11 (orig) | local | 40 |
| Fixed | UTC with Z | 0 |
| Fixed | local | 0 |

What the 41 were:
- Apple: no HRV on any day, no nap field, workouts with no start time, and a 40 minute afternoon nap counted as night sleep (475 vs 435).
- WHOOP: UTC times read as local, so a 17:00 run showed 23:00, a 07:00 workout showed 13:00, and a 23:20 ride on a trip moved to the next day.
- Garmin: time in bed missing on every day, and a UTC-only start read as local (13:00 instead of 07:00).

## Constant memory (Apple export, padded)

```
   20 MB file:   118044 records, peak   17 MB,    4.3 s, right days: True
  500 MB file:  2906044 records, peak   17 MB,   93.6 s, right days: True
constant memory: yes
```

## Round 11 packages' own tests with the fixed files dropped in

These breaks are expected: the fixed files change the workout format on purpose.

- Apple (32 tests): 1 failure, test_workout_units. Workouts now carry `start` and `utc_offset`.
- WHOOP (30 tests): 1 failure, test_workout. Start is now `2026-03-02T17:00`, not `17:00`.
- Garmin (31 tests): 3 failures. Start is now a full date and time, and the report counts UTC-only starts.

None is a lost value. When the fixed files are merged, those three tests need the new format.

## Verified

- All three fixed importers agree with the synthetic truth on every field, in both WHOOP time modes.
- Every fix is marked in the code and listed in FIXES.md; the orig copies have no marks.
- Apple reading is constant memory: 17 MB peak at 20 MB and at 500 MB.
- Garmin reads one JSON file at a time (a generator).
- Standard library only; no personal data.

## Not verified

- Real Apple, WHOOP or Garmin exports. Formats come from the Round 11 packages, not real files.
- Whether real WHOOP exports write UTC with Z or local time. Both are handled.
- WHOOP files are still read whole (50 MB cap per file), and Garmin memory is bounded by its largest JSON file (100 MB cap). Only Apple was tested at 500 MB.
- Garmin sleep calendarDate is taken as the wake day.
- The nap rule (asleep ending 10:00 to 19:59 local, under 4 hours) is a guess.
- Nothing was run on Windows.
