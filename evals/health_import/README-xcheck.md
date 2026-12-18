# dec10-12-1-health-xcheck

One normalized schema for the three health importers from Round 11 (Apple Health, WHOOP, Garmin), a cross-check that reads the same synthetic week from all three and lists every disagreement, fixed copies of the importers, and a constant-memory test.

## What is here

- `schema.json`: the normalized day and workout fields. Every field names its unit. Workouts carry a full local start (`YYYY-MM-DDTHH:MM`) and its UTC offset.
- `normalize.py`: turns each importer's output into the schema, and `--combine` merges sources with a fixed preference order and records which source each field came from.
- `importers/orig/`: the Round 11 importers, unchanged.
- `importers/fixed/`: the same files with 8 fixes, each marked `XCHECK FIX n`. See FIXES.md.
- `make_same.py`: writes one synthetic week as an Apple export, a WHOOP zip and a Garmin zip, plus `truth.json`. Includes a trip to another time zone, a nap, HRV, and a workout Garmin gives only as a UTC timestamp.
- `xcheck.py`: reads all three, compares with the truth, prints each disagreement, exits 1 if there are any.
- `memcheck.py`: pads the Apple export to the sizes you give and reads each in a child process, reporting peak memory.

## Commands

```
python3 -B -m unittest discover -s tests
python3 -B xcheck.py            # fixed importers: 0 disagreements
python3 -B xcheck.py --orig     # Round 11 importers: 41 disagreements
python3 -B normalize.py --combine apple_export.xml whoop.zip garmin.zip --tz -06:00
python3 -B memcheck.py 20 500   # the 500 MB constant-memory run (about 2 minutes)
```

Set `XCHECK_BIG_MB=500` to run the 500 MB check inside the tests.

## Time zones

- Apple: local time with its own offset; kept as is.
- WHOOP: a time ending in Z is moved by the row's time zone column. With no time zone column it stays UTC (offset +00:00) and is counted in the report, because its day may be off.
- Garmin: an epoch start is UTC. With `--tz` it is moved to that offset; without it it stays UTC (+00:00) and is counted. Either way the offset is written on the workout.

Python standard library only. Synthetic data only.
