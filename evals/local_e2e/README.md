# D12-3 local stack, end to end

Claude Duet package D12-3, kept as an eval harness. Its `stack/*/tools.json` (7 tools) is this harness's own
fixture, not the app's tool list: the app's candidate list is D12-19's 20 tools in `basil/brain/toolschemas/`
(chosen because it covers set_timer, set_light, scenes, music and notes and keeps the app's argument names
for the five shared tools). The four `E2E FIX` changes are not applied to `basil/brain/local*.py`; that is
local-model wiring work. Tests (repo root): pytest, or `python -B -m unittest discover -s evals/local_e2e/tests`.

Runs the 60 D10-9 eval cases through the whole local chain, against a fake Ollama that makes the mistakes
small models really make, and reports the pass rate for each memory tier.

    router (D10-8) -> prompts (D11-4) -> fake Ollama -> JSON repair (D11-5) -> tool guard (D11-4)
    -> fallback (D11-6) -> scoring (D10-9)

Two copies of the stack sit side by side:

- `stack/orig/`: the Round 10 and 11 files, unchanged.
- `stack/fixed/`: the same files with four marked fixes (search for `E2E FIX`).

## Run it

    python e2e.py                  both stacks, 5 fault draws per case and tier (1,500 runs each)
    python e2e.py --stack fixed
    python e2e.py --json out.json
    python -m unittest discover -s tests -v

Standard library only. No network, no real model, no API key. Cloud fallback stays off in every run.

## Outcomes

- **pass**: the right tool and arguments, or the right reply.
- **asked**: nothing ran and the user was asked to say it again. Safe, but not a pass.
- **wrong action**: a tool ran that shouldn't have, or with wrong arguments. The worst outcome.
- **wrong reply**: no tool ran, but the reply was wrong, empty or made up a fact.

## The fake Ollama (fakeollama.py)

Seeded, so every run gives the same numbers. Smaller models fail more often (55% of answers for a 1B model
down to 6% for a 70B), and a retry repeats the same mistake 25 to 60% of the time. Fault kinds: prose around
the JSON, code fences, single quotes, trailing commas, cut-off answers, `<tool_call>` tags, prose with no
JSON, wrong tool names, numbers as strings, renamed arguments, wrong dates, duplicate or dropped calls, a
guessed time or device, a call written as text in native mode, empty answers, timeouts and a made-up number
in the final reply. The mix is an assumption, not measured on real models.

## The fixes

1. **Call written as text** (json_repair.py, `read_message`): in native tool mode, a reply whose whole
   content is JSON naming an offered tool is read as that tool call. An unknown tool gets a retry; plain
   words stay a reply.
2. **Timeouts** (fallback.py): a first timeout on the smallest model is retried once before the user is asked.
   A bigger model still drops to the smaller one, as before.
3. **Empty answers** (fallback.py, `answer_failure`): no tool call and no words is a failure to retry, not
   a blank reply.
4. **Guessed time or device** (toolguard.py, `grounded`), added because wrong actions are the most harmful:
   a reminder needs a time the user said, and a device must be the one the user's words point to. Otherwise
   the model is told to ask.

See RESULTS.md for the numbers.
