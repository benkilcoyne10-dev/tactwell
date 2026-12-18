# Minimal permission checks (D14-16 follow-up)

> Merge note (Claude Duet round 12-14 merge): placed as `basil.autonomy.permissions`, not wired yet.
> `safety.py` and `policy.py` now import their neighbours relatively (script runs still work).
> `guard.py` is this package's own copy of D14-4 and stays here: the local engine's guard is built into
> its turn loop, not a module to share.

The owner's answer to the D14-16 timers question was "I want minimal permission checks." This package sets that as
the default. It is a new file on top of D14-16; D14-16's zip is not changed.

Builds on: D14-16 action safety table (`dec11-14-16-safety`) and D14-4 guard (`dec11-14-4-guard`).
`safety.py` and `guard.py` are copied unchanged; the new rules are in `policy.py`, the settings in `policy.json`.

## Default ("minimal")

| What | Default |
|---|---|
| Reading anything (states, history) | acts |
| Timers, scenes, lights, plugs, thermostat, media, reminders | act without asking |
| Sending messages, making calls | ask first |
| Buying, paying, moving money | ask first |
| Any action proposed after this turn read email, web or file text | ask first (D14-4 guard) |
| Locks, garage doors and gates, alarm, cameras | refused (read-only) |
| Anything not in the table (scripts, unknown tools, odd names) | asks |

Two extra safety points: a scene whose name sounds like a door, lock, alarm or camera asks, and if the app
passes the scene's devices (`scene_members`), a scene that includes a lock or camera is refused like the lock
itself. When one action names several devices, the strictest one decides.

## Every rule is a setting

Edit `policy.json` (or pass your own dict to `merged`). Switching something off moves it one step:

- `act_without_asking.<row>`: false makes that row ask first.
- `confirm_messages_and_calls`, `confirm_money`: false lets those act without asking.
- `confirm_after_reading_outside_text`: false lets actions go ahead even after reading an email, page or file.
- `block_locks`, `block_garage`, `block_alarm`, `block_cameras`: false makes them ask instead of refusing.
  They never act without a question, whatever the settings.

`warnings(settings)` returns plain sentences for the Settings screen when a question has been switched off,
for example "Text in an email, web page or file could make me do things without asking you first."

A missing settings file gives the defaults. A bad file is left untouched, the defaults are used, and a plain
error is returned to show. Values that aren't true/false are ignored.

## Use

```
python policy.py                # prints the table for the defaults
python policy.py policy.json    # prints it for a settings file, plus any warnings
```

```python
from policy import decide, load_settings
settings, error = load_settings("policy.json")
d = decide({"name": "climate.set_temperature", "args": {"entity_id": "climate.hall"}}, turn, settings)
d.verdict    # "act", "ask" or "refuse"; d.say is the question or reason
```

## Tests

```
python -m unittest discover -s tests
```

23 tests: the minimal rows act (14 example actions), the three confirms stay, the four blocks stay, unknown
still asks, strictest target wins, scenes that touch locks, each of the 7 act rows switched off on its own,
the confirm switches, blocks switched off ask but never act, the guard after reading an email (and its
switch), offered tools only, the settings file (missing, broken and left untouched, wrong types), warnings,
the copied files unchanged, and no network code.

## Verified

- Tests pass on Python 3.11, 3.12 and 3.13 (Linux).

## Not verified

- Not wired into the app or tried against a real Home Assistant.
- Not run on Windows.
- Scene contents are only checked when the app passes them in; Home Assistant scripts still ask.
- Whether to switch off the email/web guard or the money question is the owner's call; both stay on by default.
