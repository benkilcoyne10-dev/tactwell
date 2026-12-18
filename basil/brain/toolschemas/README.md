# dec10-12-19-schemas: tool-call schemas for Ollama structured output

20 tool schemas (timers, reminders, lights, scenes, weather, calendar read, notes, music), a validator,
and fixes for two common slips. Standard library only. Nothing is sent anywhere.

## Files

- `make_tools.py`: writes `tools.json` (the 20 tools, each with good and bad examples and argument aliases).
- `tools.json`: the tools. The five names the app already uses (set_reminder, control_device, get_calendar,
  add_task, get_weather) keep their argument names.
- `schemas.py`: validator, lint, the two format modes, coerce() and check_call(). See its docstring.

## Two ways to use it with Ollama

1. One step: pass `call_format(tools)` as `format`. The model answers `{"tool": ..., "args": {...}}`, or
   `{"tool": "none", "reply": "..."}` for a plain answer, so a prose answer no longer reads as a failed call.
   Each tool's arguments are tied to its name with anyOf.
2. Two steps, for small models or if anyOf grammars are slow: `pick_format(tools)` picks the tool, then
   `args_format(tool)` gets its arguments.

Either way, run `check_call(tools, answer)` on what comes back before doing anything. It renames known
aliases (for example `brightness_pct` to `brightness`), turns "40" or "40%" into 40 where a number is
expected, and lists any problem by kind: missing, extra, type, enum, range, length, pattern, unknown_tool.

## Test

```
python3 -B schemas.py lint
python3 -B -m unittest discover -s tests
python3 -B schemas.py check '{"tool": "set_timer", "args": {"duration": "300"}}'
```

## What lint enforces

At most 20 tools; snake_case names; a description each; objects closed with additionalProperties false;
only keywords this validator understands; every number with a minimum and maximum; every free-text field
with a maxLength; patterns anchored; aliases point to real arguments; every good example passes and every
bad example fails.

## Verified

- Lint passes with 0 problems; 26 tests pass on Python 3.11, 3.12 and 3.13 (Linux).
- tools.json matches what make_tools.py writes.

## Not verified

- Not run against a real Ollama. Whether its grammar handles `anyOf`, `const`, `pattern` and number ranges
  as written here needs a try with the models the app uses. If not, use the two-step mode.
- How these names fit the live app's tool router: only the five shared names were matched, from the
  Round 12 local test stack (D12-3).
- Not run on Windows.
