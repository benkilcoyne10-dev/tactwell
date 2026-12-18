# D14-23 Crash grouper

> Merge note (Claude Duet round 12-14 merge): a dev tool. It reads the app's own log as it is:
> `python scripts/crash_groups/crashes.py <data dir>/logs/basil.log`. That log has no time zone, so the
> times shown are the PC's local time even though they end in Z.
> Tests run from the repo suite.

Reads Python tracebacks from log files and shows the 5 crashes that happen most, with how often and when
each was first and last seen. Personal folder names in paths are masked.

Builds on: Q106 release scanner (`106-release-scan`) for the home-path rule. The masking here uses the same
pattern (`C:\Users\<name>`, `/home/<name>`, `/Users/<name>`, generic names left alone), written fresh; no Q106
file is copied.

## Use

```
python make_crashes.py > crash.log          # a made-up log to try it on
python crashes.py crash.log
python crashes.py crash.log --json --top 10
```

Input can be plain log text (a time stamp on the line before `Traceback`, or on the same line) or JSON lines
with `time` and `traceback` fields. Times are shown in UTC.

Example output (from the made-up log):

```
81 tracebacks in 7 groups. Top 5:
1. KeyError x35  (first 2026-12-01T22:32:00Z, last 2026-12-18T12:23:00Z)  skills/timer.py, in parse_duration  [c7f2ae1928]
   e.g. 'ten'
2. TimeoutError x23  (first 2026-12-01T10:22:00Z, last 2026-12-17T00:49:00Z)  models/local.py, in _post  [c6cc249dab]
   e.g. no reply from 127.0.0.1:31973 after 84 s
3. FileNotFoundError x9  ...  basil/store.py, in load
   e.g. [Errno 2] No such file or directory: 'C:\Users\<user>\\AppData\\Basil\\cache\...
```

## How crashes are grouped

Signature = the last exception's type plus the last 3 frames (file name and function). Line numbers and the
message are left out, so one bug stays one group after an edit or with different values in its message.
With chained exceptions ("During handling of the above exception..."), the last one counts. A traceback cut
off before its exception line is counted as "cut off or unreadable", not grouped.

## Tests

```
python -m unittest discover -s tests
```

14 tests: line numbers and values don't split a group; type and frames do; only the last 3 frames count;
chained exceptions; first and last seen across time zones and orders; the top 5 from a 200-crash log; plain
and JSON lines agree; cut-off tracebacks; a time stamp on the Traceback line and missing times; an empty log;
masking on Windows, Linux and Mac paths with generic names left alone; no made-up personal folder name in any
output; the command line (text, JSON, missing file); the generator repeats with a seed.

## Verified

- Tests pass on Python 3.11, 3.12 and 3.13 (Linux).

## Not verified

- Only made-up tracebacks were used, not real Basil logs.
- Not run on Windows; Windows paths are tested as text only.
- Only standard CPython traceback text is read. Exception groups (`ExceptionGroup`, the `|` layout) and
  multi-line messages are not split into their parts.
