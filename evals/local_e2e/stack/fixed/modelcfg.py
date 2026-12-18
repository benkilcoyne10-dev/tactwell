"""The one settings file (models.json) and the one tool list (tools.json) that the router, the tool guard, the
watchdog and the eval runner all read. Standard library only.

    python modelcfg.py            check both files and say what is wrong, in plain words

load() checks every section and the places where two parts must agree, so a mistake shows up once, here,
instead of as odd behaviour in one part.
"""
import json
import os
import sys
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
MODELS = os.path.join(HERE, "models.json")
TOOLS = os.path.join(HERE, "tools.json")
LOOPBACK = ("127.0.0.1", "localhost", "::1")

GUARD_KEYS = ("max_tools", "max_steps", "max_repeats", "fails_to_trip", "trip_seconds")
WATCHDOG_KEYS = ("every_s", "load_timeout_s")
EVAL_KEYS = ("timeout_s", "temperature", "seed")


class ConfigError(ValueError):
    pass


def _positive(section, name, keys):
    for k in keys:
        v = section.get(k)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0 or (v == 0 and k != "temperature"):
            raise ConfigError("%s.%s must be a positive number" % (name, k))


def check(cfg):
    """Raise ConfigError for the first problem. Also runs the router's own tier checks."""
    import router  # the tier rules live with the code that uses them
    if not isinstance(cfg, dict):
        raise ConfigError("models.json must be a JSON object")
    url = cfg.get("ollama_url")
    if not isinstance(url, str) or urllib.parse.urlsplit(url).hostname not in LOOPBACK:
        raise ConfigError("ollama_url must point at this computer (127.0.0.1, localhost or ::1)")
    try:
        router.check_config(cfg)
    except router.ConfigError as e:
        raise ConfigError(str(e))
    for name, keys in (("guard", GUARD_KEYS), ("watchdog", WATCHDOG_KEYS), ("evals", EVAL_KEYS)):
        if not isinstance(cfg.get(name), dict):
            raise ConfigError("models.json needs a %s section" % name)
        _positive(cfg[name], name, keys)
    # Where two parts must agree.
    if cfg["rules"]["many_tools"] > cfg["guard"]["max_tools"]:
        raise ConfigError("rules.many_tools is above guard.max_tools, so the router would never see that many "
                          "tools and never pick the large model for that reason")
    for t in cfg["tiers"]:
        if t["large"]["max_tools"] < min(cfg["guard"]["max_tools"], t["small"]["max_tools"] + 1):
            raise ConfigError("tier %s GB: the large model takes fewer tools than the small one hands over"
                              % t["ram_gb"])
    return cfg


def load(path=MODELS):
    try:
        with open(path, encoding="utf-8-sig") as f:
            cfg = json.load(f)
    except OSError as e:
        raise ConfigError("couldn't read %s: %s" % (path, e.strerror or e))
    except ValueError as e:
        raise ConfigError("%s isn't valid JSON: %s" % (os.path.basename(path), e))
    return check(cfg)


def check_tools(registry):
    """The tool guard's registry rules, plus: every parameter block is an object schema and internet is a flag."""
    import toolguard
    problems = toolguard.check_registry(registry)
    for t in registry if isinstance(registry, list) else []:
        if isinstance(t, dict) and "internet" in t and not isinstance(t["internet"], bool):
            problems.append("The tool %s has an internet value that isn't true or false." % t.get("name"))
        if isinstance(t, dict) and not t.get("keywords"):
            problems.append("The tool %s has no keywords, so the guard would never offer it." % t.get("name"))
    return problems


def load_tools(path=TOOLS):
    with open(path, encoding="utf-8-sig") as f:
        registry = json.load(f)
    problems = check_tools(registry)
    if problems:
        raise ConfigError("tools.json: " + " ".join(problems))
    return registry


def internet_tools(registry):
    return {t["name"] for t in registry if t.get("internet")}


def guard_limits(cfg):
    g = cfg["guard"]
    return {"max_tools": int(g["max_tools"]), "max_steps": int(g["max_steps"]), "max_repeats": int(g["max_repeats"]),
            "trip_after": int(g["fails_to_trip"]), "open_for": float(g["trip_seconds"])}


def context_for(cfg, tag):
    """num_ctx for a model tag named in models.json, or None for a tag it doesn't list."""
    import router
    for t in cfg["tiers"]:
        for role in ("small", "large"):
            if router.norm(t[role]["tag"]) == router.norm(tag or ""):
                return t[role]["context"]
    return None


def main(argv=None):
    try:
        load(argv[0] if argv else MODELS)
        registry = load_tools(argv[1] if argv and len(argv) > 1 else TOOLS)
    except ConfigError as e:
        print("Problem: %s" % e)
        return 1
    print("models.json and tools.json are fine (%d tools)." % len(registry))
    return 0


if __name__ == "__main__":
    sys.path.insert(0, HERE)
    sys.exit(main(sys.argv[1:]))
