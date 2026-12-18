# One data layout

This is the single answer to where user data lives. D10-14 (safe update) and D10-18 (privacy and delete) disagreed. **D10-14 wins.**

## The layout

```
<install folder>\
  app\            the version that runs: code, its .venv, VERSION. No user data.
  app.previous\   the version before, for rollback. No user data.
  app.new\  app.discard\  app.failed\    only during or after an update. No user data.
  data\           settings.json, chat, memory, reminders, health, house, pairing, logs, status.json
  voices\         voice samples and the speaker profile
  .env            settings, including any cloud key
  update-journal.json, backups\, restore-report-*.txt
```

`layout.json` says the same thing for code. Every tool reads paths from it, or from a map that a test keeps in step with it.

## Why this one

- An update renames whole version folders. If user data sat inside `app\`, every update would have to copy it across, and a rollback would put back an old copy of it. Beside the version folders, an update never touches it.
- D10-14's swap step already moves `data\`, `voices\` and `.env` up out of `app\` the first time it runs. So every install that has had one safe update is in this layout.
- D10-18 wrote its delete map as `app\data`, `app\voices` and `app\.env`. On an install that has had a safe update, that map finds nothing: "delete my data" deletes nothing and says so. That is the main bug this item fixes.

## The old layout

An install that has never had a safe update still has `app\data`, `app\voices` and `app\.env`. Tools must handle it:

| Layout | What is there | What tools do |
|---|---|---|
| new | `data\`, `voices\` or `.env` beside app | Use those paths |
| old | only `app\data`, `app\voices` or `app\.env` | Use the same paths inside app |
| none | no user data yet | Write the new layout |
| mixed | user data in both places | Backup and restore stop and change nothing (exit 7). The log scan reads both and warns. Delete removes both. |

Paths in maps and in backup zips are always written the new way. Only the path on disk changes.

## How mixed can happen

If an update moves data up and then fails its health check, rollback puts the old version back. If that old version reads `app\data`, it starts with no data and writes new files there. Now there are two copies and it isn't clear which one is current. Nothing here guesses: backup and restore stop, and the message asks for a diagnostics bundle. Merging the two copies is left as a decision for the project owner.

## What changed to match

| Package | Change in this package |
|---|---|
| D11-29 backup and restore | `backup2.ps1`, `restore2.ps1`, `backup_model2.py`, `backup-map2.json`: read and write the layout the install uses; zips keep new-layout paths; exit 7 on mixed. Old D11-29 zips still restore. |
| D11-28 redaction | `logscan2.py --install <folder>`: scans every place logs can be in either layout, plus copies left in version folders, so nothing is missed. The D11-28 files are carried unchanged. |
| D10-18 delete | `privacy-data-map2.json`: each category lists both layouts and the version-folder copies. Drop it in as `data-map.json`; the D10-18 code reads it as is. |
| D10-14 update | No change. It defines the layout. |

## Not verified

- Which app versions read `data\` beside app and which read `app\data`. The live app code was not read for this.
- What the one-zip installer creates on a fresh install. Restore into an install with no user data writes the new layout.
- That the rollback case above happens in practice. It follows from D10-14's steps on paper.
