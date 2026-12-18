# Results: dec10-12-2-layout

## Test command

```
PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover -s tests
```

## Before (tests copied alone, no package code)

```
ModuleNotFoundError: No module named 'backup_model2'   (x3)
Ran 3 tests in 0.000s
FAILED (errors=3)
```

## After

```
Ran 65 tests in 0.2s
OK
```

- 24: the D11-29 twin tests, carried over unchanged except the file names.
- 18: the D11-29 static checks on the PowerShell, carried over, plus 4 new layout checks.
- 23: new layout tests (detect, backup and restore across layouts, mixed, old D11-29 zips, log scan, delete map).

Passed on Python 3.11, 3.12 and 3.13 (ship log).

## The bug this found in D10-18

The D10-18 delete code run against its own map and against `privacy-data-map2.json`, on two fake installs (run from the D10-18 package folder):

```
new data-map.json 0 files would go: []
new privacy-data-map2.json 4 files would go: ['data/chat/c.json', 'data/logs/app.log', 'data/memory/a.json', 'voices/v.wav']
old data-map.json 4 files would go: ['app/data/chat/c.json', 'app/data/logs/app.log', 'app/data/memory/a.json', 'app/voices/v.wav']
old privacy-data-map2.json 4 files would go: ['app/data/chat/c.json', 'app/data/logs/app.log', 'app/data/memory/a.json', 'app/voices/v.wav']
```

On an install that has had a safe update, the D10-18 "delete my data" finds nothing to delete. The new map fixes that without a code change. Settings and `.env` still go only with -IncludeSettings.

## Verified

- Backup from an old-layout install writes new-layout paths in the zip; restoring it into a fresh install puts files beside app.
- A new-layout backup restored into an old-layout install goes inside app, and `.env` is merged there.
- Mixed installs: backup saves nothing and restore writes nothing (exit 7). The log scan reads both and warns.
- Zips made the D11-29 way (no layout field) still restore.
- The log scan finds private data in old-layout logs, in `status.json`, and in copies left in `app.previous`, and never prints the matched text.
- `backup-map2.json`, `privacy-data-map2.json` and `layout.json` agree (tested).
- The PowerShell keeps PS 5.1 syntax, checks the layout before reading or writing, and uses the same messages and exit codes as the twin (read as text).

## Not verified

- Nothing was run on Windows. The PowerShell and the Pester file were not run.
- Which app versions read `data\` beside app and which read `app\data`. The live app code was not read.
- What the one-zip installer creates. Restore into an empty install writes the new layout.
- That a rollback after the first safe update really leaves data in two places (LAYOUT.md explains the case; it follows from D10-14 on paper).
- `privacy-data-map2.json` was checked with the D10-18 Python twin only, not `delete_my_data.ps1`.
