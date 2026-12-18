"""A second turn never resends earlier thinking: its signature no longer matches once old context is removed."""
from basil.brain.engine import Brain

THINK = {"type": "thinking", "thinking": "", "signature": "s"}


def test_old_thinking_leaves_with_the_old_context() -> None:
    use = {"type": "tool_use", "id": "t1", "name": "x", "input": {}}
    messages = [
        {"role": "user", "content": [{"type": "text", "text": "<context>\nnoon\n</context>"},
                                     {"type": "text", "text": "is it locked"}]},
        {"role": "assistant", "content": [THINK, use]},
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1", "content": "ok"}]},
        {"role": "assistant", "content": [{"type": "redacted_thinking", "data": "d"}, {"type": "text", "text": "Yes."}]},
        {"role": "assistant", "content": [THINK]},
    ]
    Brain._retire_context(messages)
    assert messages == [
        {"role": "user", "content": [{"type": "text", "text": "is it locked"}]},
        {"role": "assistant", "content": [use]},
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1", "content": "ok"}]},
        {"role": "assistant", "content": [{"type": "text", "text": "Yes."}]},
    ]
