"""Picks a local model for each turn: a small fast one for chit-chat and device commands, a large one for planning,
many tools or long context. Falls back to whatever is installed when a model is missing. Standard library only.

    python router.py --ram 16 "turn on the kitchen lights"
    python router.py --ram 32 --tools 12 "plan my week around the dentist and the school run"
    python router.py --ram 16 --check          # which models from models.json are installed

The decision never calls a model; it only reads the turn, the tool list size and the history size.
"""
import argparse
import json
import os
import re
import sys
import urllib.parse
import urllib.request

# BEGIN NAME
APP_NAME = "Tactwell"
# END NAME

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_CONFIG = os.path.join(HERE, "models.json")
OLLAMA = "http://127.0.0.1:11434"
CHARS_PER_TOKEN = 4  # rough English average; good enough to pick a model

DEVICE = re.compile(
    r"\b(turn|switch|flip)\s+(on|off)\b|\b(dim|brighten)\b|\b(lock|unlock)\b|\b(open|close)\s+the\s+(garage|blinds|"
    r"shades|curtains|door|gate)\b|\bthermostat\b|\bset\s+(the\s+)?(heat|temperature|temp|ac|lights?|volume|thermostat)"
    r"\b|\b(volume|mute|unmute)\b|\b(play|pause|resume|skip|next song|stop the music)\b|\blights?\b.*\b(on|off|to)\b|"
    r"\bhouse mode\b|\b(good ?night|i'?m home|leaving now)\b", re.I)
CHAT = re.compile(
    r"^\s*(hi|hey|hello|yo|thanks|thank you|thx|good (morning|afternoon|evening)|how are you|what'?s up|lol|haha|"
    r"nice|cool|ok(ay)?|tell me a joke|who are you)\b", re.I)
PLAN = re.compile(
    r"\b(plan|planning|schedule (my|a|the)|organi[sz]e|itinerary|prioriti[sz]e|figure out|work out|compare|"
    r"pros and cons|step[- ]by[- ]step|steps to|strategy|budget|break (it|this) down|draft|write (me )?(a|an)|"
    r"summari[sz]e|explain why|why (did|does|is)|what should i|help me (decide|choose|plan)|research)\b", re.I)
MULTI_STEP = re.compile(r"\b(and then|after that|then also|first .{1,60} then|as well as)\b", re.I)
FOLLOW_UP = re.compile(r"^\s*(yes|yeah|yep|no|nope|ok(ay)?|sure|do it|go ahead|sounds good|the (first|second|third|"
                       r"last) one|that one|both|neither|cancel( that)?|never ?mind)\b[.! ]*$", re.I)


class ConfigError(ValueError):
    pass


def load_config(path=DEFAULT_CONFIG):
    with open(path, encoding="utf-8") as f:
        cfg = json.load(f)
    check_config(cfg)
    return cfg


def check_config(cfg):
    tiers = cfg.get("tiers")
    if not isinstance(tiers, list) or not tiers:
        raise ConfigError("models.json needs a list of tiers")
    last = 0
    for t in tiers:
        ram = t.get("ram_gb")
        if not isinstance(ram, (int, float)) or ram <= last:
            raise ConfigError("tiers must be in rising order of ram_gb")
        last = ram
        for role in ("small", "large"):
            m = t.get(role)
            if not isinstance(m, dict) or not isinstance(m.get("tag"), str) or not m["tag"].strip():
                raise ConfigError("tier %s GB needs a %s model with a tag" % (ram, role))
            for k in ("approx_gb", "context", "max_tools"):
                if not isinstance(m.get(k), (int, float)) or m[k] <= 0:
                    raise ConfigError("tier %s GB %s model needs a positive %s" % (ram, role, k))
            if m["approx_gb"] > ram:
                raise ConfigError("tier %s GB: %s needs more memory than the tier has" % (ram, m["tag"]))
        if t["small"]["approx_gb"] > t["large"]["approx_gb"]:
            raise ConfigError("tier %s GB: the small model is bigger than the large one" % ram)
    for k in ("many_tools", "long_context_share", "short_words", "follow_up_words"):
        if k not in cfg.get("rules", {}):
            raise ConfigError("rules needs " + k)


def pick_tier(cfg, ram_gb):
    """The biggest tier that fits in this much memory; the smallest one if even that doesn't fit."""
    tiers = cfg["tiers"]
    fit = [t for t in tiers if t["ram_gb"] <= ram_gb + 0.5]  # 15.6 GB reported for a 16 GB machine still counts
    return fit[-1] if fit else tiers[0]


def detect_ram_gb():
    """Total memory in GB, or None if this system can't say."""
    try:
        with open("/proc/meminfo", encoding="ascii") as f:
            for line in f:
                if line.startswith("MemTotal:"):
                    return int(line.split()[1]) / 1024 / 1024
    except OSError:
        pass
    if sys.platform == "win32":
        import ctypes

        class Status(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
        s = Status()
        s.dwLength = ctypes.sizeof(Status)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s)):
            return s.ullTotalPhys / 1024 ** 3
    return None


def estimate_tokens(text_or_chars):
    n = text_or_chars if isinstance(text_or_chars, int) else len(text_or_chars or "")
    return (n + CHARS_PER_TOKEN - 1) // CHARS_PER_TOKEN


def classify(cfg, tier, text, tools=0, history_chars=0, previous_role=None):
    """Return ("small" or "large", [reasons in plain words])."""
    rules = cfg["rules"]
    words = len((text or "").split())
    small, large = tier["small"], tier["large"]
    tokens = estimate_tokens(history_chars) + estimate_tokens(text)
    if tokens > small["context"] * rules["long_context_share"]:
        return "large", ["long conversation (about %d tokens)" % tokens]
    if tools > min(rules["many_tools"], small["max_tools"]):
        return "large", ["%d tools offered" % tools]
    if previous_role and words <= rules["follow_up_words"] and FOLLOW_UP.match(text or ""):
        return previous_role, ["short follow-up, stays with the last model"]
    if PLAN.search(text or ""):
        return "large", ["planning or writing"]
    if MULTI_STEP.search(text or ""):
        return "large", ["several steps in one request"]
    if DEVICE.search(text or "") and words <= rules["short_words"] * 2:
        return "small", ["device command"]
    if CHAT.match(text or "") and words <= rules["short_words"]:
        return "small", ["chit-chat"]
    if words <= rules["short_words"]:
        return "small", ["short question"]
    return "large", ["longer request"]


def norm(tag):
    tag = tag.strip().lower()
    return tag if ":" in tag else tag + ":latest"


def is_installed(tag, installed):
    return norm(tag) in {norm(t) for t in installed}


class Decision(dict):
    """model, role, reasons, fell_back, warning (plain words) and num_ctx to send to Ollama."""


def choose(cfg, ram_gb, text, installed, tools=0, history_chars=0, previous_role=None):
    tier = pick_tier(cfg, ram_gb)
    role, reasons = classify(cfg, tier, text, tools, history_chars, previous_role)
    other = "large" if role == "small" else "small"
    tokens = estimate_tokens(history_chars) + estimate_tokens(text)
    lower = [t for t in reversed(cfg["tiers"]) if t["ram_gb"] < tier["ram_gb"]]
    order = [(tier[role], role, False)]
    order += [(t[role], role, True) for t in lower]
    order += [(tier[other], other, True)] + [(t[other], other, True) for t in lower]
    seen = set()
    for model, got_role, fell in order:
        if norm(model["tag"]) in seen:
            continue
        seen.add(norm(model["tag"]))
        if not is_installed(model["tag"], installed):
            continue
        d = Decision(model=model["tag"], role=got_role, reasons=reasons, fell_back=fell or got_role != role,
                     num_ctx=model["context"], warning="")
        if d["fell_back"]:
            d["warning"] = "%s isn't installed, so %s is answering. To add it: ollama pull %s" % (
                tier[role]["tag"], model["tag"], tier[role]["tag"])
        if tokens > model["context"]:
            d["warning"] = (d["warning"] + " " if d["warning"] else "") + (
                "The conversation is longer than this model can read; the oldest messages will be left out.")
        return d
    # nothing from models.json is installed: any installed model is better than none
    if installed:
        tag = sorted(installed)[0]
        return Decision(model=tag, role=role, reasons=reasons, fell_back=True, num_ctx=small_ctx(cfg),
                        warning="None of the suggested models is installed, so %s is answering. To add the "
                                "suggested one: ollama pull %s" % (tag, tier[role]["tag"]))
    return Decision(model=None, role=role, reasons=reasons, fell_back=True, num_ctx=0,
                    warning="No local model is installed. To add one: ollama pull %s" % tier["small"]["tag"])


def small_ctx(cfg):
    return cfg["tiers"][0]["small"]["context"]


def installed_models(base=OLLAMA, timeout=3):
    """Tags Ollama has, from its /api/tags. Only asks this computer."""
    host = urllib.parse.urlsplit(base).hostname
    if host not in ("127.0.0.1", "localhost", "::1"):
        raise ValueError("Only an Ollama on this computer is asked: " + base)
    with urllib.request.urlopen(base.rstrip("/") + "/api/tags", timeout=timeout) as r:
        data = json.load(r)
    return [m.get("name") or m.get("model") for m in data.get("models", []) if m.get("name") or m.get("model")]


def main(argv=None):
    p = argparse.ArgumentParser(description=APP_NAME + " model router")
    p.add_argument("text", nargs="?", default="")
    p.add_argument("--ram", type=float, help="memory in GB (default: this computer's)")
    p.add_argument("--tools", type=int, default=0, help="how many tools this turn offers")
    p.add_argument("--history-chars", type=int, default=0)
    p.add_argument("--previous", choices=["small", "large"])
    p.add_argument("--installed", help="comma-separated tags instead of asking Ollama")
    p.add_argument("--config", default=DEFAULT_CONFIG)
    p.add_argument("--ollama", default=OLLAMA)
    p.add_argument("--check", action="store_true", help="list the suggested models and whether each is installed")
    a = p.parse_args(argv)
    cfg = load_config(a.config)
    ram = a.ram if a.ram else detect_ram_gb()
    if not ram:
        print("Couldn't read this computer's memory; pass --ram.")
        return 2
    if a.installed is not None:
        installed = [t for t in a.installed.split(",") if t.strip()]
    else:
        try:
            installed = installed_models(a.ollama)
        except (OSError, ValueError) as e:
            print("Couldn't reach Ollama at %s (%s). Is it running?" % (a.ollama, getattr(e, "reason", e)))
            return 2
    tier = pick_tier(cfg, ram)
    if a.check:
        for role in ("small", "large"):
            tag = tier[role]["tag"]
            print("%-5s %-16s %s" % (role, tag, "installed" if is_installed(tag, installed) else
                                     "missing: ollama pull " + tag))
        return 0
    d = choose(cfg, ram, a.text, installed, a.tools, a.history_chars, a.previous)
    print(json.dumps(d, indent=2))
    return 0 if d["model"] else 1


if __name__ == "__main__":
    sys.exit(main())
