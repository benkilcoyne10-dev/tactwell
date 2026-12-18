"""Which local model answers: one for spoken turns, one for background summaries, per hardware tier.

From Claude Duet's router (package D14-1), with the table taken from the Dec 10 open-models research
(hud/research/gemini-dr-2026-12-10-open-models.md) and the Dec 8 tool test on this PC:

* A spoken turn goes to a fast model with thinking off (under a second to the first word is the goal).
* Email, calendar and health summaries may use a larger model, but only one that's already on this PC.
* Abliterated or uncensored models are never used, whoever picked them.
* llama3.2 (3B) is weak at tools and gemma3 has none: they may chat, but are never offered tools.
* Nothing is downloaded here. ``recommend`` names the model to *offer*; pulling it is the owner's click.

    pick(role, tier, installed, preferred=None, pinned=False) -> Route
"""
from __future__ import annotations

import re
from typing import Any, NamedTuple

BANNED = re.compile(r"abliterat|uncensor|unfilter|jailbr|no[-_ ]?guard|nsfw", re.IGNORECASE)
TAG = re.compile(r"^[a-z0-9][a-z0-9._/-]{0,80}(:[a-z0-9][a-z0-9._-]{0,60})?$", re.IGNORECASE)

# research tiers: 1 = 8 GB, no GPU; 2 = 16 GB, no GPU; 3 = 16-32 GB with an 8-12 GB GPU; 4 = 64-128 GB unified
LABELS = {1: "8 GB, no graphics card", 2: "16 GB or more, no graphics card", 3: "a graphics card with 8 GB or more",
          4: "64 GB or more of shared memory"}
QWEN3_4B = ("qwen3:4b-instruct-2507-q4_K_M", "qwen3:4b-instruct")
TABLE: dict[int, dict[str, tuple[str, ...]]] = {
    1: {"voice": QWEN3_4B + ("qwen3:1.7b",), "background": QWEN3_4B},
    2: {"voice": QWEN3_4B + ("qwen3.5:4b",), "background": ("qwen3.5:9b", "gemma4:12b")},
    3: {"voice": ("qwen3.5:4b",) + QWEN3_4B, "background": ("qwen3.5:9b", "gemma4:12b")},
    4: {"voice": ("qwen3.6:35b", "qwen3.5:35b", "qwen3.5:4b") + QWEN3_4B,
        "background": ("gpt-oss:120b", "qwen3.5:122b", "gemma4:26b")},
}
# what onboarding offers to download (the first voice tag per tier: measured on the Dec 8 tool test where we could)
RECOMMEND = {1: "qwen3:4b-instruct-2507-q4_K_M", 2: "qwen3:4b-instruct-2507-q4_K_M", 3: "qwen3.5:4b",
             4: "qwen3.5:35b"}
DOWNLOAD_GB = {"qwen3:4b-instruct-2507-q4_K_M": 2.5, "qwen3.5:4b": 3.4, "qwen3.5:35b": 24.0}


class Route(NamedTuple):
    model: str        # "" when nothing usable is installed
    tools: bool       # offer tools (False: plain chat only)
    think: bool | None  # False: send think off; None: leave it to the model (no switch, or gpt-oss)
    tier: int
    role: str         # "voice" or "background"
    reason: str


def banned(tag: str | None) -> bool:
    return bool(BANNED.search(tag or ""))


def allowed_tag(tag: Any) -> bool:
    return isinstance(tag, str) and bool(TAG.match(tag)) and not banned(tag)


def base(tag: str) -> str:
    return tag.removesuffix(":latest")


def _params_b(info: dict[str, Any]) -> float:
    found = re.match(r"([\d.]+)\s*([MB])", str(info.get("params") or ""), re.IGNORECASE)
    if not found:
        return 0.0
    n = float(found.group(1))
    return n / 1000 if found.group(2).upper() == "M" else n


def tool_ok(info: dict[str, Any]) -> bool:
    """Good enough to be offered tools: says it has them, and isn't a small llama or a gemma3 (Dec 8 test:
    llama3.2 passed 2-4 of 33; gemma3 has no tool support)."""
    family = str(info.get("family") or "").lower()
    caps = info.get("capabilities")
    if caps is not None and "tools" not in caps:
        return False
    if family.startswith(("gemma3", "gemma2")):
        return False
    return not (family == "llama" and 0 < _params_b(info) <= 3.5)


def think_flag(info: dict[str, Any]) -> bool | None:
    """Send think off to a model that can think; gpt-oss can't switch it off (it gets reasoning_effort low)."""
    family = str(info.get("family") or "").lower()
    if "gptoss" in family or "gpt-oss" in family:
        return None
    return False if "thinking" in (info.get("capabilities") or ()) else None


def tier_of(hw: Any) -> int:
    """1-4, "3", or the hardware detector's dict. Unknown counts as tier 1, the safest."""
    if isinstance(hw, dict):
        hw = hw.get("tier")
    try:
        n = int(hw)
    except (TypeError, ValueError):
        return 1
    return n if n in TABLE else 1


def _find(tag: str, installed: dict[str, dict[str, Any]]) -> str | None:
    for name in installed:
        if base(name) == base(tag):
            return name
    return None


def pick(role: str, hw: Any, installed: dict[str, dict[str, Any]], preferred: str | None = None,
         pinned: bool = False) -> Route:
    """The model for ``role`` ("voice" or "background") on this tier, from what's ``installed`` (name -> info:
    family, params, capabilities). ``preferred`` is the configured model; ``pinned`` means the owner chose it on
    Systems, so it's kept even if it can only chat."""
    tier = tier_of(hw)
    usable = {n: i for n, i in installed.items() if allowed_tag(n)}
    refused = [n for n in installed if banned(n)]
    note = f" ({', '.join(refused)} never used)" if refused else ""

    def route(name: str, why: str) -> Route:
        info = usable[name]
        ok = tool_ok(info)
        think = think_flag(info)
        why += "" if ok else "; chat only, no tools"
        return Route(name, ok, think, tier, role, why + note)

    pref = _find(preferred, usable) if preferred and allowed_tag(preferred) else None
    if preferred and banned(preferred):
        note = f"; {preferred} refused: abliterated or uncensored models are never used" + note
    need_tools = role == "voice"  # a background summary is one plain completion
    if pref and (pinned or not need_tools or tool_ok(usable[pref])):
        return route(pref, "the model chosen in settings")
    lists = [TABLE[tier][role]] + ([TABLE[tier]["voice"]] if role == "background" else [])
    for tags in lists:
        for tag in tags:
            name = _find(tag, usable)
            if name and (not need_tools or tool_ok(usable[name])):
                if role == "background" and tags is not TABLE[tier][role]:
                    return route(name, f"tier {tier}: no larger model on this PC, the voice model does it")
                return route(name, f"tier {tier} pick")
    if pref:
        return route(pref, "the configured model (no better one on this PC)")
    good = min((n for n in usable if tool_ok(usable[n])), key=lambda n: _params_b(usable[n]) or 99, default=None)
    if good:
        return route(good, "the smallest tool-capable model on this PC")
    if usable:
        return route(sorted(usable)[0], "the only kind of model on this PC")
    return Route("", False, None, tier, role, "no usable local model on this PC" + note)


def recommend(hw: Any) -> dict[str, Any]:
    """What to offer for download on this tier (never pulled from here)."""
    tier = tier_of(hw)
    tag = RECOMMEND[tier]
    return {"tier": tier, "label": LABELS[tier], "model": tag, "gb": DOWNLOAD_GB.get(tag)}
