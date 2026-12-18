# 0.1.5 release notes draft (D13-12)

> Merge note (Claude Duet round 12-14 merge): a draft and its checker only. The real 0.1.5 notes are
> owned by the release work on the release line; use `notes015.py check` there as a lint. Tests run
> from the repo suite.

A draft only; nothing is published. Written from the eight PR titles in the queue and nothing else, with a checker that proves no line says more than its titles.

## Files

- `NOTES-0.1.5.md`: the draft notes (9 lines in What's new, Changes and Under the hood, plus a one-line summary).
- `SOURCES.md`: each PR title as given and where it is used.
- `CHECK-0.1.5.md`: one step per line to try on the release build before publishing.
- `notes015.json`: the source; `notes015.py check` runs the rules, `notes015.py render` rebuilds the three files.

## Rules the checker enforces

- Every line names its PR titles, and all eight titles are used.
- Every word in a line appears in its titles (simple endings like -s, -ed and said/says count as the same word), apart from short glue words (a, the, you, app, assistant, new, too and the like). "Faster", "settings stay", "on Mac" or "more secure" are caught.
- No AI or tool credit lines, no hype words, no exclamation marks, no PR numbers in the notes, 20 words or fewer per line.
- The app's name appears at most once per file and only inside a NAME block (it comes from the PR #48 title).

## Test

```
python -B notes015.py check
python -B -m unittest discover -s tests
```

## To fill before publishing

- {DATE}. A Known issues section was left out because the titles name none; add one if the release has any.

## Verified

- `notes015.py check`: 10 lines, 8 PR titles, 0 problems. 12 tests pass on Python 3.11, 3.12 and 3.13 (Linux).
- The three rendered files match the source.

## Not verified

- Whether each change works. Only the titles were read, not the code; do CHECK-0.1.5.md on the release build first.
- Two titles are unclear to a user: "an update reaches the old browser" and "the install count". The draft keeps their words rather than guess what they mean; reword once the owner says.
- Not run on Windows.
