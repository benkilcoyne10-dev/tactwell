"""Warm-start planner for Ollama, from Claude Duet package D14-5. Standard library only.

plan(event, state) is pure: it returns the load and unload steps to take. LocalEngine.warm_on_wake carries them
out against Ollama:
  load   = POST /api/generate {"model", "keep_alive"} with no prompt (Ollama loads the model and returns)
  unload = POST /api/generate {"model", "keep_alive": 0}

Changes from the package: tiers 2-4 keep the voice model loaded for good (-1), as Tactwell's fast model has been
since Dec 7 (a reload is the slow part on a laptop); state may carry "sizes" (GB per tag, from Ollama's own list);
the HTTP client is LocalEngine's.

Events:
  wake_word        -> preload the voice model while the user is still talking
  background_job   -> load the background model if memory allows, else run the job on the voice model
  memory_low       -> unload the background model first, then the voice model only if still short
  idle             -> nothing; keep_alive lets Ollama unload on its own
"""
# keep_alive per tier (Ollama duration strings). Tier 1 unloads the background model right after the job.
KEEP_ALIVE = {
    1: {"voice": "5m", "background": "0"},
    2: {"voice": -1, "background": "2m"},
    3: {"voice": -1, "background": "5m"},
    4: {"voice": -1, "background": "30m"},
}
HEADROOM_GB = {1: 1.5, 2: 2.0, 3: 2.0, 4: 4.0}
# Rough resident size (GB, 4-bit) used only for planning. Unknown tags count as 6 GB.
SIZE_GB = {"qwen3:4b-instruct": 3.3, "qwen3.5:4b": 3.4, "gemma4": 4.0, "qwen3:8b": 5.9, "qwen3:14b": 10.0,
           "qwen3:32b": 21.0, "llama3.2:3b": 2.6}


def size_of(model, sizes=None):
    return (sizes or {}).get(model) or SIZE_GB.get(model, 6.0)


def plan(event, state):
    """state: {"tier", "voice", "background", "loaded": [tags], "free_gb"} -> list of steps."""
    tier = state.get("tier") if state.get("tier") in KEEP_ALIVE else 1
    ka = KEEP_ALIVE[tier]
    loaded = list(state.get("loaded") or [])
    free = float(state.get("free_gb", 0))
    head = HEADROOM_GB[tier]
    voice, bg = state["voice"], state["background"]
    sizes = state.get("sizes")
    steps = []

    def unload(m, why):
        nonlocal free
        steps.append({"op": "unload", "model": m, "why": why})
        loaded.remove(m)
        free += size_of(m, sizes)

    if event == "wake_word":
        if voice in loaded:
            steps.append({"op": "touch", "model": voice, "keep_alive": ka["voice"], "why": "already loaded; refresh keep_alive"})
            return steps
        need = size_of(voice, sizes)
        if free - need < head and bg in loaded and bg != voice:
            unload(bg, "make room for the voice model")
        if free - need < head:
            steps.append({"op": "skip", "model": voice, "why": "not enough free memory to preload; first reply will be slow"})
            return steps
        steps.append({"op": "load", "model": voice, "keep_alive": ka["voice"], "why": "wake word heard"})
        return steps
    if event == "background_job":
        if bg in loaded:
            steps.append({"op": "touch", "model": bg, "keep_alive": ka["background"], "why": "already loaded"})
            return steps
        need = size_of(bg, sizes)
        if free - need < head:
            steps.append({"op": "use", "model": voice, "why": "not enough memory for %s; running the job on the voice model" % bg})
            return steps
        steps.append({"op": "load", "model": bg, "keep_alive": ka["background"], "why": "background job"})
        return steps
    if event == "memory_low":
        target = float(state.get("need_gb", head))
        if bg in loaded and bg != voice and free < target:
            unload(bg, "memory low")
        if voice in loaded and free < target:
            unload(voice, "memory still low")
        if not steps:
            steps.append({"op": "none", "why": "nothing loaded to free"})
        return steps
    if event == "idle":
        return [{"op": "none", "why": "keep_alive will unload on its own"}]
    raise ValueError("unknown event %r" % event)
