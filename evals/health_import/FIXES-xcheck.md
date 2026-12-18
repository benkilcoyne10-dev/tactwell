# Where the three importers disagreed, and the fix

`python xcheck.py --orig` reads one synthetic week from all three Round 11 importers. Before: 41 fields
disagree with the truth. After (`python xcheck.py`): 0. Fixes are in `importers/fixed`, each line marked
`XCHECK FIX n`; `importers/orig` holds the Round 11 files unchanged.

| # | Where | Disagreement | Fix |
|---|---|---|---|
| 1 | Apple | HRV was never read, so Apple days had none while WHOOP had it. | Reads HRV (SDNN, ms) and gives the day's median as `hrv_sdnn_ms`. |
| 2 | Apple | Workouts had no start time at all. | Keeps the local start and its UTC offset. |
| 3 | Apple | A daytime nap was added to the night's sleep (475 minutes instead of 435). WHOOP keeps naps apart. | Asleep that ends 10:00-19:59 local and lasts under 4 hours counts as a nap, kept apart. |
| 4 | WHOOP | A time ending in Z (UTC) was read as local time and the time zone column was ignored. A 23:20 ride on a trip landed on the next day at 07:20. | A Z time is moved by the row's time zone column. With no time zone it stays UTC (offset +00:00) and is counted in the report, because the day may be off. A time with its own offset is already local. |
| 5 | WHOOP, Garmin | Workout starts were a bare HH:MM, so the day was only implied. | Starts are YYYY-MM-DDTHH:MM, local. WHOOP also gives the offset. |
| 6 | Garmin | A start given only as epoch milliseconds (UTC) was read as local time (13:00 instead of 07:00). | Epoch starts are UTC. With `--tz` they are moved to that offset; without it they stay UTC with offset +00:00 and are counted in the report. Either way the offset is explicit. |
| 7 | Garmin | No time in bed, though the export has awake minutes. | In bed = asleep + awake. |
| 8 | Garmin | All JSON files, up to 500 MB, were held in memory at once. | One file at a time. |

## Schema differences fixed in normalize.py (not bugs in one importer)

| Before | After |
|---|---|
| `resting_hr` (Apple) and `rhr` (WHOOP, Garmin) | `resting_hr_bpm` |
| `in_bed_minutes` (Apple) and `in_bed` (WHOOP) | `in_bed_minutes` |
| `workouts` (Apple, WHOOP) and `activities` (Garmin); `type` and `activity` | `workouts`, each with `type` and `source_type` |
| `Running`, `running`, `TraditionalStrengthTraining`, `Weightlifting`, `strength_training` | one list: running, walking, cycling, swimming, strength, yoga, rowing, hiit, other |
| HRV with no method; WHOOP's is RMSSD, Apple's is SDNN | `hrv_ms` plus `hrv_method`; combine() never averages the two |
| Minutes and kcal as floats on one source, whole on another; km to 1 or 2 places | whole minutes and kcal, km to 2 places |
| Steps 0 or missing | null when the source has none (WHOOP has no steps) |
| Source-only values mixed in with the shared ones | `extra`: WHOOP recovery, strain, sleep performance; Garmin stress, sleep score, day kcal |
