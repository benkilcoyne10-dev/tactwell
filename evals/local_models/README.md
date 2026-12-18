# Local model evals

Before/after numbers for the local Ollama path, on models already installed. Nothing is downloaded and no tool
ever runs: calls are only scored.

* `harness.py`: runs a checkout's own `LocalEngine` (`--repo`) on two test sets and records time to first token
  (TTFT) on the wire.
  * `--mode before` uses the old `_stream`.
  * `--mode after` uses the new `reply()`: think off, thinking stripped, written calls recovered, arguments cleaned.
* `--eval d14`: Claude Duet's D14-3 set. It has 120 home requests over 8 tools, 20 of which must call nothing. It is
  scored by `tooleval.score_case`, and `cases.py`, `tools.json`, `tooleval.py` and `toolparse.py` are copied
  unchanged.
* `--eval dec8`: the Dec 8 test, which is 33 requests on Tactwell's own compact/full prompt. It is read from its
  folder (`--dec8`).
* `coldwarm.py`: measures TTFT with the voice model unloaded, then again after `warm_on_wake()` loads it.
* `tool_pruning.py`: tool pruning (`basil/brain/prune.py`) on the real toolbelt. With no flags it prints shortlist
  recall and schema tokens for the prompts in `tests/tool_pruning_prompts.py` (no model needed). `--live N` also asks
  an installed model to pick a tool for N of them three ways: pruned, the fixed toolbelt (pruning off), and every
  schema at once.

```
python -B evals/local_models/harness.py --repo . --mode after --eval d14 --model qwen3:4b-instruct-2507-q4_K_M --out after.json
python -B evals/local_models/coldwarm.py --model qwen3:4b-instruct-2507-q4_K_M
```
