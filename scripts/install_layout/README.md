# dec10-12-2-layout

One answer to where user data lives, and the D11-28 and D11-29 tools fixed to follow it.

**Short version:** user data sits beside the version folders (`data\`, `voices\`, `.env`), as the D10-14 update design says. Installs that never had a safe update still keep it inside `app\`, so every tool handles both. If data is in both places, backup and restore stop and change nothing. LAYOUT.md has the details.

## Files

- `LAYOUT.md`: the answer, why, and what changed to match.
- `layout.json`, `layout.py`: the same layout for code (detect new / old / mixed / none, real paths, log places).
- `backup2.ps1`, `restore2.ps1`, `backup_model2.py` (their Python twin), `backup-map2.json`: the D11-29 backup and restore, changed to follow the layout. New exit code 7: user data is in two places.
- `logscan2.py`: the D11-28 scanner pointed at an install folder. It finds every place logs can be.
- `logscan.py`, `redact2.py`, `redact68.py`, `redact68.sha256`: the D11-28 files, unchanged, so the scanner runs here.
- `privacy-data-map2.json`: the D10-18 delete map, fixed to cover both layouts.

## Use (Windows, not run here)

```
powershell -NoProfile -File .\backup2.ps1
powershell -NoProfile -File .\restore2.ps1 -Backup D:\MyBackups\user-data-backup-20261210-090000.zip
python logscan2.py --install C:\path\to\install
```

## Tests

```
PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover -s tests
```

`tests/backup_restore2.Tests.ps1` is a Pester file for Windows. It was not run.

Standard library only. Synthetic data only. Nothing is sent anywhere.
