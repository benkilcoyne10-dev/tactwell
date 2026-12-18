# RESULTS: dec10-12-21-fuzz2

## Before (tests alone, no code)

```
$ python3 -B -m unittest discover -s tests
ModuleNotFoundError: No module named 'fuzz_import'
FAILED (errors=1)
```

## Workout parser (the D11-27 fuzzer, copied)

```
$ python3 -B fuzz.py run --target workout --n 4000 --seed 2 --fixed   (also seeds 3 and 4)
workout (fixed): 4014 inputs, 0 crash kinds
$ python3 -B fuzz.py run --target workout --n 4000 --seed 2           (as shipped in D11-12)
workout (original): 4014 inputs, 1 crash kinds
  rule: a clock time with 60 or more after a colon was saved   x19   shortest: '9:99rowed'
```

That one is D11-27's fix 4, already in its fixed copy. Nothing new was found.

## Health importers

Before (D12-1 copies), seeds 1 to 3, 3,000 inputs each per importer: 13 crash kinds (7 Apple, 4 WHOOP,
2 Garmin), saved to crash_corpus.py.

```
$ python3 -B fuzz_import.py replay
13 saved crashes, 13 still fail (original)
$ python3 -B fuzz_import.py replay --fixed
13 saved crashes, 0 still fail (fixed)
$ python3 -B fuzz_import.py run --target all --n 3000 --seed 1 --fixed   (seeds 1 to 6)
apple (fixed): 3000 inputs, 0 crash kinds
whoop (fixed): 3000 inputs, 0 crash kinds
garmin (fixed): 3000 inputs, 0 crash kinds
```

D12-1's own tests with these fixed files dropped in: 18 tests OK (1 skipped, the 500 MB run);
`xcheck.py`: 0 disagreement(s).

## Tests

```
$ python3 -B -m unittest discover -s tests
Ran 10 tests in 1.5s
OK
```
