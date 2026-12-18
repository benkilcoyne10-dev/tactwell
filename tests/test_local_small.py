"""A model the router offers no tools (llama3.2: the "chat" tier) gets plain chat: no tools, a short prompt."""
import asyncio
from types import SimpleNamespace

from basil.brain.engine import Conversation
from basil.brain.local_engine import SMALL_PROMPT_TOKENS, LocalEngine, approx_tokens
from basil.skills.registry import ToolContext, ToolRegistry


def test_small_model_gets_no_tools_and_a_short_prompt():
    sent = {}

    class Small(LocalEngine):
        async def context_length(self, model):
            return 4096

        async def _stream(self, messages, tools, session, model="", *a, **kw):
            sent.update(messages=messages, tools=tools)
            return "391.", [], "391."

        async def keep_warm(self, *a, **kw):
            return True

    async def run():
        engine = Small(SimpleNamespace(), ToolRegistry(), "http://127.0.0.1:1/v1", "llama3.2", lambda: "x" * 90000)
        engine._tiers["llama3.2"] = "chat"  # what tier() finds for llama3.2 (model_router: no tools)
        convo = Conversation("s")
        convo.messages = [{"role": "user", "content": "old " * 4000},
                          {"role": "assistant", "content": [{"type": "text", "text": "ok"}]},
                          {"role": "system", "content": "live context note"},
                          {"role": "user", "content": "What is 17 times 23?"}]
        return await engine.turn(convo, ToolContext(session="s")), convo

    out, convo = asyncio.run(run())
    assert out == {"text": "391.", "tool_calls": []} and sent["tools"] == []
    assert sum(approx_tokens(m) for m in sent["messages"]) <= SMALL_PROMPT_TOKENS + 40
    assert sent["messages"][-1]["content"] == "What is 17 times 23?"
    # 0.2.0's chat tier keeps the live context note (as a <context> block); 0.1.x's plain chat dropped it
    assert convo.messages[-1]["role"] == "assistant"
