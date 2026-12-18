# The fixes

Each fix is in `importers/fixed/`, marked `FUZZ2 FIX n`. `importers/orig/` holds the D12-1 files unchanged.
A value that is out of range is dropped and counted in the importer's report, the same way each importer
already handles other bad values. Nothing new is raised.

| # | Importer | What broke | Example (shortened) | Fix |
|---|---|---|---|---|
| 1 | Apple | A workout with duration -1 or 9999 minutes, distance -1 or 1441 km, or energy -1 or over 20,000 kcal was saved as is (4 crash kinds) | `<Workout duration="-1" ...>` | Each value must be 0 to 1,440 minutes, 0 to 1,000 km, 0 to 20,000 kcal, or it is dropped and counted |
| 2 | Apple | A step record of 99999999999 made a day of billions of steps | `<Record type="...StepCount" value="99999999999" ...>` | A single step record over 200,000 is a bad value |
| 3 | WHOOP | Offsets like -14:30 or +14:01 were kept on workouts | time zone column `-1430` | Offsets over 14 hours, or with 60 or more minutes, count as unreadable (the time stays UTC and is counted) |
| 4 | WHOOP | 9999-12-31 plus an offset raised OverflowError and stopped the import | start `9999-12-31 13:00:00Z`, zone `UTC+14:00` | The time is treated as unreadable ("bad time") |
| 5 | WHOOP | Several naps on one day could add up to more than 24 hours | two nap rows of 1,000 minutes | A nap that would take the day over 1,440 minutes is skipped and counted |
| 6 | WHOOP | With no duration, a workout's minutes came from end minus start, even when they were days apart | start 2026-03-05, end 2026-03-12 | A workout over a day long gets no minutes, and is counted |
| 7 | Garmin | A start given as NaN or Infinity (Garmin JSON can hold them) raised ValueError or OverflowError | `"beginTimestamp": NaN` | The start is treated as unreadable |
