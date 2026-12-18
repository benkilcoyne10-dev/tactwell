"""Counts the prompt tokens a local model server reads for each request, and how many it reuses from its cache.

Standard library only. No model and no real tokenizer: the numbers are counts from stand-ins, made the same way for
"switch off" and "switch on", so the two can be compared with each other (not with a real tokenizer's counts).

* ``render``: a request (messages and tools, as LocalEngine sends them) written out the way a Qwen3 chat template
  writes it for the model (ChatML: the system text, then the tool list inside the system turn, then the
  conversation, then the opening of the assistant's turn). A stand-in for the template in the model file.
* ``tokens``: a stand-in tokenizer: a word with the space before it is one token, a long word is cut every 6
  letters, each digit and each run of punctuation is one token, the chat markers are one token each.
* ``PrefixCache``: one cache slot, as a llama.cpp or Ollama runner keeps it: what it last read plus what it wrote.
  A new prompt reuses the longest common prefix, in tokens, and reads the rest. A prompt that matches all the way
  still reads its last token (the server needs it to start writing).

    python -B scripts/first_sound_count.py selftest
"""
from __future__ import annotations

import json
import re
import sys
from typing import Any, Iterable

MARKERS = ("<|im_start|>", "<|im_end|>", "<tool_call>", "</tool_call>", "<tool_response>", "</tool_response>",
           "<tools>", "</tools>")
_MARK = re.compile("(" + "|".join(re.escape(m) for m in MARKERS) + ")")
_PIECE = re.compile(r" ?[A-Za-z]+| ?\d| ?[^\sA-Za-z\d]+|\s+")
LONG = 6  # letters per token in a long word

TOOLS_HEAD = ("# Tools\n\nYou may call one or more functions to assist with the user query.\n\n"
              "You are provided with function signatures within <tools></tools> XML tags:\n<tools>")
TOOLS_TAIL = ("\n</tools>\n\nFor each function call, return a json object with function name and arguments within "
              "<tool_call></tool_call> XML tags:\n<tool_call>\n{\"name\": <function-name>, \"arguments\": "
              "<args-json-object>}\n</tool_call>")


def tokens(text: str) -> list[str]:
    """The stand-in tokenizer (see the module's note)."""
    out: list[str] = []
    for part in _MARK.split(text):
        if not part:
            continue
        if part in MARKERS:
            out.append(part)
            continue
        for m in _PIECE.finditer(part):
            piece = m.group(0)
            word = piece.lstrip(" ")
            if word.isalpha() and len(word) > LONG:
                lead = piece[: len(piece) - len(word)]
                out.append(lead + word[:LONG])
                out.extend(word[i:i + LONG] for i in range(LONG, len(word), LONG))
            else:
                out.append(piece)
    return out


def _args(raw: Any) -> str:
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return raw
    return json.dumps(raw, ensure_ascii=False)


def _call(c: dict[str, Any]) -> str:
    fn = c.get("function") or c
    return ("<tool_call>\n{\"name\": " + json.dumps(fn.get("name", "")) + ", \"arguments\": "
            + _args(fn.get("arguments", {})) + "}\n</tool_call>")


def assistant_text(message: dict[str, Any]) -> str:
    """What the model wrote for one assistant message (its words, then its tool calls), as the template shows it."""
    body = str(message.get("content") or "")
    for c in message.get("tool_calls") or []:
        body += ("\n" if body else "") + _call(c)
    return body


def render(messages: list[dict[str, Any]], tools: Iterable[dict[str, Any]] = (), opening: bool = True) -> str:
    """The request as the model reads it (a Qwen3-style ChatML stand-in)."""
    tools = list(tools or ())
    msgs = list(messages)
    out = []
    system = ""
    if msgs and msgs[0].get("role") == "system":
        system = str(msgs.pop(0).get("content") or "")
    if tools:
        head = (system + "\n\n" if system else "") + TOOLS_HEAD
        body = "".join("\n" + json.dumps(t, ensure_ascii=False) for t in tools)
        out.append("<|im_start|>system\n" + head + body + TOOLS_TAIL + "<|im_end|>\n")
    elif system:
        out.append("<|im_start|>system\n" + system + "<|im_end|>\n")
    i = 0
    while i < len(msgs):
        m = msgs[i]
        role = m.get("role")
        if role == "tool":  # a run of tool results is one user turn
            parts = []
            while i < len(msgs) and msgs[i].get("role") == "tool":
                parts.append("<tool_response>\n" + str(msgs[i].get("content") or "") + "\n</tool_response>")
                i += 1
            out.append("<|im_start|>user\n" + "\n".join(parts) + "<|im_end|>\n")
            continue
        if role == "assistant":
            out.append("<|im_start|>assistant\n" + assistant_text(m) + "<|im_end|>\n")
        else:
            out.append(f"<|im_start|>{role}\n" + str(m.get("content") or "") + "<|im_end|>\n")
        i += 1
    if opening:
        out.append("<|im_start|>assistant\n")
    return "".join(out)


def common_prefix(a: list[str], b: list[str]) -> int:
    n = 0
    for x, y in zip(a, b):
        if x != y:
            break
        n += 1
    return n


class PrefixCache:
    """One cache slot (see the module's note)."""

    def __init__(self) -> None:
        self.held: list[str] = []

    def read(self, prompt: list[str], wrote: list[str]) -> tuple[int, int]:
        """The prompt is read and ``wrote`` is written after it: (tokens read, tokens reused)."""
        reused = common_prefix(self.held, prompt)
        if prompt and reused >= len(prompt):
            reused = len(prompt) - 1  # the last prompt token is read again to start writing
        self.held = list(prompt) + list(wrote)
        return len(prompt) - reused, reused


def count(requests: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Each request (``messages``, ``tools``, ``reply``: the assistant message it got back, ``kind``, ``turn``) run
    through one cache slot in order: its prompt tokens, read and reused."""
    cache = PrefixCache()
    rows = []
    for r in requests:
        prompt = tokens(render(r["messages"], r.get("tools") or ()))
        reply = r.get("reply")
        wrote = tokens(assistant_text(reply) + "<|im_end|>") if isinstance(reply, dict) else ["<x>"]
        read, reused = cache.read(prompt, wrote)
        rows.append({"turn": r.get("turn"), "kind": r.get("kind", "turn"), "round": r.get("round", 0),
                     "prompt": len(prompt), "read": read, "reused": reused})
    return rows


# ------------------------------------------------------------------------------------------------ self-test
def selftest() -> int:
    fails = []

    def check(ok: bool, what: str) -> None:
        if not ok:
            fails.append(what)

    check(tokens("Turn on the kitchen lights.") == ["Turn", " on", " the", " kitche", "n", " lights", "."],
          "words, a long word and a full stop")
    check(tokens("at 10:30") == ["at", " 1", "0", ":", "3", "0"], "digits one by one")
    check(tokens("<|im_start|>user\nhi<|im_end|>") == ["<|im_start|>", "user", "\n", "hi", "<|im_end|>"],
          "chat markers are one token")
    sys_msg = {"role": "system", "content": "You are a helper."}
    t1 = [sys_msg, {"role": "user", "content": "lights on"}]
    tool = {"type": "function", "function": {"name": "set_light", "description": "Set a light.",
                                             "parameters": {"type": "object", "properties": {}}}}
    text = render(t1, [tool])
    check(text.startswith("<|im_start|>system\nYou are a helper.\n\n# Tools") and text.endswith(
        "<|im_start|>assistant\n"), "system first, tools in the system turn, the assistant's opening last")
    reply = {"role": "assistant", "content": "", "tool_calls": [
        {"function": {"name": "set_light", "arguments": "{\"on\": true}"}}]}
    t2 = [*t1, reply, {"role": "tool", "content": "{\"ok\": true}"}]
    rows = count([{"messages": t1, "tools": [tool], "reply": reply},
                  {"messages": t2, "tools": [tool], "reply": {"role": "assistant", "content": "Done."}}])
    p1 = len(tokens(render(t1, [tool])))
    check(rows[0]["read"] == p1 and rows[0]["reused"] == 0, "a cold cache reads everything")
    # the second prompt starts with the first one's text up to the assistant's opening, then what it wrote
    check(rows[1]["reused"] >= p1 and rows[1]["read"] < rows[1]["prompt"] - p1 + 1,
          "the next round reuses the first prompt and what it wrote")
    other = [{"role": "system", "content": "You are a helper!"}, {"role": "user", "content": "lights on"}]
    rows = count([{"messages": t1, "tools": [tool], "reply": reply}, {"messages": other, "tools": [tool]}])
    check(rows[1]["reused"] == len(tokens("<|im_start|>system\nYou are a helper")), "a change early costs the rest")
    rows = count([{"messages": t1, "tools": [tool], "reply": reply}, {"messages": t1, "tools": [tool]}])
    check(rows[1]["read"] == 1, "the same prompt again reads one token")
    print("selftest:", "ok" if not fails else "FAILED: " + "; ".join(fails))
    return 1 if fails else 0


if __name__ == "__main__":
    if sys.argv[1:] == ["selftest"]:
        raise SystemExit(selftest())
    print(__doc__)
