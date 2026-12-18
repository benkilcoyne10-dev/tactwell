# RESULTS: dec10-12-19-schemas

## Before (tests alone, no code)

```
$ python3 -B -m unittest discover -s tests
ModuleNotFoundError: No module named 'schemas'
FAILED (errors=1)
```

## After

```
$ python3 -B schemas.py lint
20 tools: 0 problem(s)
$ python3 -B -m unittest discover -s tests
Ran 26 tests in 0.19s
OK
$ python3 -B schemas.py check '{"tool": "set_timer", "args": {"duration": "300"}}'
{"tool": "set_timer", "args": {"seconds": 300}, "fixes": [["arg_alias", "duration -> seconds"], ["string_number", "seconds: '300' -> 300"]], "problems": []}
```
