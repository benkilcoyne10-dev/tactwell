# D14-24 Settings migrations

> Merge note (Claude Duet round 12-14 merge): placed as a dev tool, not wired. Its setting names are made up (see below), so it is a pattern
> for the app's settings file, not a migration for it yet. Match the steps to the real settings first.
> Tests run from the repo suite.

Moves an old settings file up to the newest version, one step at a time, with a backup first.

Builds on: D14-16b minimal permission checks (`dec11-14-16b-minimal`). The newest version (4) adds a
`permissions` section with the same keys as D14-16b's settings, so its `load_settings` reads every one. Its
"a bad file is left untouched, with a plain error" rule is kept here too.

## Use

```
python settings_migrate.py settings.json --dry-run    # what would change; writes nothing
python settings_migrate.py settings.json              # up to version 4
python settings_migrate.py settings.json --to 3       # stop at version 3
```

## The versions

The steps are examples of the pattern; the setting names are made up for this package and need matching to
Basil's real settings file before use.

| Step | What changes |
|---|---|
| 1 to 2 | `wake_word` (one) becomes `wake_words` (a list) |
| 2 to 3 | `speech_speed` as a percent (120) becomes `voice.rate` (1.2); a plain `voice` name becomes `voice.name` |
| 3 to 4 | a `permissions` section on the minimal profile. An old `confirm_timers: true` is kept as "ask before timers" (profile `custom`) |

A file with no `version` is treated as version 1.

## Rules

- **Backup first:** `settings.json.v1.bak` is written and read back before anything else. An older backup is
  never overwritten (the next one is `.v1.bak.2`).
- **Unknown keys are kept**, at every level, including inside `permissions`.
- **A bad file is left untouched**, with no backup and a plain sentence: not JSON (with the line), not a
  settings section, a version that isn't a whole number, or a version newer than this code knows.
- **All or nothing:** every step runs on a copy first. If one fails, the error names the step and the file
  isn't touched. The new file is written beside the old one and swapped in, so a crash can't leave half a
  file. If that save fails, the old file stays and the error says where the backup is.
- Text with a byte-order mark (as Notepad can save) is read; the new file is saved as plain UTF-8.

## Tests

```
python -m unittest discover -s tests
```

18 tests: each step; the version 4 shape matches D14-16b; no key is dropped; the full run with the backup
checked byte for byte; running again does nothing; backups never overwritten; stopping at a version and going
on later; dry run; byte-order mark and non-English text; not JSON, not an object, five bad versions, a too-new
version and unreadable bytes all leave the file untouched (bytes and time stamp); a failing step changes
nothing; a missing file and a bad target; a failed save; the command line; the example file.

## Verified

- Tests pass on Python 3.11, 3.12 and 3.13 (Linux).

## Not verified

- Not run on Windows. `os.replace` swaps files in one go there too, but a file held open by another program
  (an editor, antivirus) can make the swap fail; that case then gives the "couldn't be saved" error.
- The setting names are made up; Basil's real settings file (newer than the Nov 26 copy here) wasn't seen.
- Version 4 starts on "minimal" because that is your choice for permission checks; an old "ask before timers"
  switch is kept as is. Whether old files should keep that, or move to minimal too, is your call.
