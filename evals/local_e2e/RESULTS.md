# D12-3 results

## Test command

    cd dec10-12-3-local-e2e
    python -m unittest discover -s tests -v

Before (tests alone, no code): `ModuleNotFoundError: No module named 'e2e'` (1 error).
After: 20 tests OK on Python 3.11, 3.12 and 3.13 (see the ship log).

## Pass rate per tier

`python e2e.py --repeats 5`: 60 cases, 5 fault draws each, per tier.

Before (orig stack):

| Tier (GB) | Pass | Asked | Wrong action | Wrong reply |
|---|---|---|---|---|
| 8 | 270/300 (90%) | 7 | 11 | 12 |
| 16 | 266/300 (89%) | 9 | 10 | 15 |
| 32 | 271/300 (90%) | 7 | 9 | 13 |
| 64 | 244/300 (81%) | 12 | 17 | 27 |
| 128 | 272/300 (91%) | 11 | 5 | 12 |
| all | 1323/1500 (88%) | 46 | 52 | 79 |

After (fixed stack):

| Tier (GB) | Pass | Asked | Wrong action | Wrong reply |
|---|---|---|---|---|
| 8 | 277/300 (92%) | 8 | 5 | 10 |
| 16 | 277/300 (92%) | 9 | 4 | 10 |
| 32 | 280/300 (93%) | 7 | 3 | 10 |
| 64 | 279/300 (93%) | 12 | 6 | 3 |
| 128 | 285/300 (95%) | 12 | 3 | 0 |
| all | 1398/1500 (93%) | 48 | 21 | 33 |

Wrong actions fell from 52 to 21 and wrong replies from 79 to 33. With faults turned off, both stacks pass
300 of 300.

The 64 GB tier was the weakest before because its model uses native tool calling, where a call written as
text was read as a reply. Fix 1 closes that.

## Top failure causes (first fault -> outcome)

| Cause | Before | After |
|---|---|---|
| call written as text -> wrong reply | 28 | 0 |
| timeout -> asked | 24 | 19 |
| empty answer -> wrong reply | 21 | 0 (5 now asked) |
| prose with no JSON -> wrong reply | 21 | 21 |
| guessed time -> wrong action | 17 | 2 |
| guessed device -> wrong action | 16 | 0 |
| wrong tool name -> asked | 13 | 13 |
| made-up number in reply -> wrong reply | 9 | 9 |
| wrong date -> wrong action | 8 | 8 |

## Next to fix

- **Prose with no JSON** ("Okay, I've done that"): the reply claims an action that never ran. Treat a reply
  that says it did something, with no tool call, as a failure to retry.
- **Made-up numbers in the final reply**: check that numbers in the reply came from a tool result.
- **Wrong dates**: compare a call's date with the day words the user said.

## Verified

- Both stacks run every case on every tier; results are the same on every run (seeded).
- Each fix is marked `E2E FIX 1` to `4` in stack/fixed and absent from stack/orig.
- Unit tests for each fix, including that plain replies and correct device calls are not blocked.
- Standard library only.

## Not verified

- The fault mix and rates are assumptions, not measured on real small models. Real numbers will differ.
- No real Ollama was run, and nothing was run on Windows.
- The fixes are in copies; they are not merged into the app.
