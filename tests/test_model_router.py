"""basil.brain.model_router: the local model for each kind of turn, per hardware tier (Duet D14-1, research table)."""
from basil.brain import model_router as R

QWEN = {"family": "qwen3", "params": "4.0B", "capabilities": ["completion", "tools", "thinking"]}
LLAMA32 = {"family": "llama", "params": "3.2B", "capabilities": ["completion", "tools"]}
GEMMA3 = {"family": "gemma3", "params": "4.3B", "capabilities": ["completion", "vision"]}
GPTOSS = {"family": "gptoss", "params": "20.9B", "capabilities": ["completion", "tools", "thinking"]}
ABLIT = {"family": "qwen35", "params": "4B", "capabilities": ["completion", "tools", "thinking"]}

# this PC, Dec 11
HERE = {"qwen3:4b-instruct-2507-q4_K_M": QWEN, "tactwell-fast:latest": QWEN, "llama3.2:latest": LLAMA32,
        "gpt-oss:20b": GPTOSS, "huihui_ai/qwen3.5-abliterated:4b": ABLIT, "basil:latest": GPTOSS}


def test_abliterated_never_used_even_when_chosen():
    r = R.pick("voice", 2, HERE, preferred="huihui_ai/qwen3.5-abliterated:4b", pinned=True)
    assert r.model == "qwen3:4b-instruct-2507-q4_K_M"
    assert "never used" in r.reason
    for role in ("voice", "background"):
        assert not R.banned(R.pick(role, 4, {"x-uncensored:7b": QWEN, "y-abliterated": QWEN}).model or "")
    assert R.pick("voice", 2, {"x-uncensored:7b": QWEN}).model == ""


def test_tier_2_voice_is_qwen3_4b_with_think_off():
    r = R.pick("voice", {"tier": 2}, HERE)
    assert (r.model, r.tools, r.think) == ("qwen3:4b-instruct-2507-q4_K_M", True, False)


def test_owner_choice_kept_when_it_can_use_tools():
    r = R.pick("voice", 2, HERE, preferred="tactwell-fast")
    assert r.model == "tactwell-fast:latest" and r.tools


def test_llama32_default_is_routed_to_a_tool_model():
    # Tactwell's old stock default: weak at tools, so a better installed model answers
    assert R.pick("voice", 2, HERE, preferred="llama3.2").model == "qwen3:4b-instruct-2507-q4_K_M"


def test_llama32_alone_chats_without_tools():
    r = R.pick("voice", 1, {"llama3.2:latest": LLAMA32})
    assert r.model == "llama3.2:latest" and not r.tools
    assert not R.pick("voice", 2, {"gemma3:4b": GEMMA3}).tools


def test_pinned_llama_is_kept_but_offered_no_tools():
    r = R.pick("voice", 2, HERE, preferred="llama3.2", pinned=True)
    assert r.model == "llama3.2:latest" and not r.tools


def test_background_uses_the_voice_model_when_no_larger_one_is_installed():
    r = R.pick("background", 2, HERE)
    assert r.model == "qwen3:4b-instruct-2507-q4_K_M"
    assert "voice model" in r.reason


def test_background_prefers_the_tier_model_when_installed():
    have = dict(HERE, **{"qwen3.5:9b": dict(QWEN, family="qwen35")})
    assert R.pick("background", 2, have).model == "qwen3.5:9b"


def test_gpt_oss_gets_no_think_flag():
    r = R.pick("voice", 4, {"gpt-oss:120b": GPTOSS}, preferred="gpt-oss:120b")
    assert r.think is None and r.tools


def test_unknown_tier_is_tier_1_and_offers_are_known_tags():
    assert R.tier_of("x") == 1 and R.tier_of(9) == 1 and R.tier_of({"tier": "3"}) == 3
    for t in (1, 2, 3, 4):
        offer = R.recommend(t)
        assert R.allowed_tag(offer["model"]) and offer["model"] in R.TABLE[t]["voice"]


def test_nothing_installed():
    r = R.pick("voice", 2, {})
    assert r.model == "" and not r.tools
