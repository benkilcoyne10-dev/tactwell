# D14-22 One-command release check

> Merge note (Claude Duet round 12-14 merge): placed as a dev tool next to the other release scripts; not added to the release flow yet.
> The release line has its own scanner; decide there whether this replaces or wraps it.
> Tests run from the repo suite.

Point it at a release zip and get one line back: `ok: ...` or the first problem.

Builds on: Q106 release scanner (`106-release-scan`) and Q124 reproducible release zip
(`124-reproducible-release-zip`). Their files are copied unchanged into `q106/` and `q124/`.

## Use

```
python releasecheck.py dist/app-0.1.0.zip
python releasecheck.py dist/app-0.1.0.zip --source build/app
```

Checks, in order, stopping at the first that fails:

1. It is a readable zip.
2. Q106 scan: no keys, tokens, emails, phone numbers, home paths, `.env` files and the like.
3. Q124 manifest: `MANIFEST.json` lists every file with the right hash, and the `.sha256` file beside the zip
   matches the zip.
4. With `--source`: Q124 rebuilds the folder with the zip's own settings and the bytes must be identical.

Exit code 0 means ok, 1 means a problem, 2 means the check couldn't run (missing file, not a zip, empty zip).
Nothing is unpacked to disk, nothing is written beside the zip, and nothing leaves the PC. A found secret is
never printed, only where it is and what kind.

Example lines:

```
ok: app-0.1.0.zip, 6 files, no secrets found, manifest and checksum match, rebuilds to the same bytes
problem: leaky.zip: app-0.1.0/app/settings.py:1: <kind of key> (+0 more)
problem: app-0.1.0.zip: app-0.1.0.zip.sha256 is missing
can't check: nope.zip not found
```

## One known false alarm

Q106 flags the Windows Sandbox account name (`WDAGUtilityAccount`), which Q140's `zip_check.py` lists as fine.
So a release that carries that file, this one included, gets a `problem:` line from the plain check.
`allow-example.txt` holds that one name; pass it with `--allow allow-example.txt` and the line clears.
The Q124 copy here stays unchanged, so its own scan shows those 2 hits.

## Tests

```
python -m unittest discover -s tests
```

13 tests: a clean zip is ok, a clean zip rebuilds to the same bytes (deflated and stored), a planted key is
caught without being printed, a planted `.env` is caught with a "more" count, an extra file not in the
manifest, a missing `.sha256`, a source changed after the build, three can't-check cases, the command always
prints exactly one line, nothing is written beside the zip, the allow list, and the Q106 and Q124 copies are unchanged.

## Verified

- Tests pass on Python 3.11, 3.12 and 3.13 (Linux).

## Not verified

- Not run on Windows. Paths in the output use the zip's forward slashes either way.
- The scan is only as good as the Q106 word lists; it doesn't prove a zip is free of secrets.
- Not yet tried on a real Basil release zip; the tests use small made-up releases.
