# Health importers: cross-check (D12-1) and fuzzing (D12-21)

Merged from two Claude Duet packages. One copy of the importers: `importers/fixed/` is D12-21's (D12-1's 8 fixes
plus 7 fuzz fixes); `importers/orig/` is D12-1's fixed copy. The Round 11 originals are not kept.
D12-1's tools (`xcheck.py`, `make_same.py`, `memcheck.py`, `normalize.py`) sit beside D12-21's and use the same
importers; see README-xcheck.md, FIXES-xcheck.md and RESULTS-xcheck.md. Not wired into the app: the app's own
health import is a different module. Standard library only, synthetic data only.

Tests (repo root): `python -B -m unittest discover -s evals/health_import/tests`, or pytest.

## D12-21: fuzzing the workout parser and the health importers

The D11-27 fuzzer was run again on the D11-12 workout parser, and a new fuzzer in the same style was run on
the D12-1 health importers (Apple Health XML, WHOOP CSV, Garmin JSON). Every crash kind found is fixed in a
new copy and saved as a test. Standard library only. Synthetic data only.

## Results

| Target | Inputs | Crash kinds before | After the fixes |
|---|---|---|---|
| Workout parser, D11-27 fixed copy | 14,000 (seeds 2 to 4 and 7) | 0 | 0 |
| Workout parser, as shipped in D11-12 | 8,000 (seeds 2 and 5) | 1, the known 9:99 clock bug D11-27 already fixed | n/a |
| Apple Health importer | 9,000 | 7 | 0 in 18,000 |
| WHOOP importer | 9,000 | 4 | 0 in 18,000 |
| Garmin importer | 9,000 | 2 | 0 in 18,000 |

The 13 importer crash kinds and their fixes are in FIXES.md. Two were real exceptions (an overflow in WHOOP
date math, NaN or Infinity epochs in Garmin). The rest were impossible values that the importers saved as
real data: negative or 9,999-minute workouts, over 500,000 steps, naps adding up to more than a day, and
time zone offsets like +14:30.

## Files

- `fuzz_import.py`: the importer fuzzer. `run`, `replay`, `--fixed`, `--save`. See its docstring for the rules.
- `importers/orig/`: the D12-1 importers (its fixed copies), unchanged.
- `importers/fixed/`: the same files with 7 fixes, each line marked `FUZZ2 FIX n`.
- `normalize_copy.py`, `schema.json`: copied from D12-1, so the fuzzer checks the normalized rows.
- `seeds.py`: one synthetic week from D12-1's make_same.py (Apple XML, WHOOP CSVs, Garmin JSONs) kept as text constants; the fuzzer writes them to a temp folder at run time, so the zip holds nothing shaped like a real health export.
- `crash_corpus.py`: the shortest input for each crash kind (a Python list, read as a literal, never run).
- `workout/`: a copy of the D11-27 fuzzer with only the workout targets (orig and fixed). Its time and
  JSON targets are not included, so run it with `--target workout`.

## Commands

```
python3 -B fuzz_import.py run --target all --n 3000 --seed 1          # D12-1 importers: 13 crash kinds
python3 -B fuzz_import.py run --target all --n 3000 --seed 1 --fixed  # fixed copies: 0
python3 -B fuzz_import.py replay --fixed                              # 13 saved crashes, 0 still fail
python3 -B workout/fuzz.py run --target workout --n 4000 --seed 2 --fixed
python3 -B -m unittest discover -s tests
```

## Verified

- 10 tests pass on Python 3.11, 3.12 and 3.13 (Linux). Every saved crash fails the D12-1 copy the same
  way and passes the fixed copy.
- D12-1's own 18 tests pass, and its cross-check still shows 0 disagreements, with these fixed files
  dropped into its importers/fixed folder.

## Not verified

- The limits are judgment calls: 1,440 minutes a day, 1,000 km and 20,000 kcal per workout, 200,000 steps in
  one record, offsets within 14 hours. Real exports were not used.
- The fixes are in copies, not merged into the app.
- Not run on Windows. The fuzzer writes temp files; paths were only tried on Linux.
