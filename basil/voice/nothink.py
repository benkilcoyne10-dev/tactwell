"""Remove reasoning blocks from a streamed model reply before text-to-speech.

Standard library only. Feed the reply chunk by chunk; each call returns only text that is safe to speak.

    s = NoThink()                 # or NoThink(mode="prefilled") / NoThink(mode="auto")
    for chunk in stream:
        speak(s.feed(chunk))
    speak(s.finish())
    s.unclosed                    # True if the reply ended inside a block (that text was dropped)

Rules:
  - Tags follow XML: no space right after "<" or "</".
  - Text between <think>...</think> (also thinking, reasoning, reflection, scratchpad, analysis, and
    tool_call by default) is never returned. Tags are case-insensitive and may carry attributes.
  - A tag split across chunks ("<th" + "ink>") is held back until it is clear whether it is a tag.
    A "<" that cannot start a hidden tag ("3 < 5", "<b>") is released at once.
  - Nested blocks are counted; the outermost close ends the block.
  - A block that never closes hides everything after its opening tag, to the end of the reply.
  - Modes for templates that open the thinking block in the prompt (the reply starts inside it and
    only the closing tag appears):
      "tags"       (default) only explicit blocks are removed. A closing tag with no opening sets
                   .stray_close; any text before it was already released. Use another mode for
                   such templates.
      "prefilled"  the reply starts inside a block; nothing is released before the first close.
      "auto"       release nothing until an opening tag, a closing tag, or hold_chars characters of
                   plain text. A closing tag first means everything before it was thinking and is
                   dropped. Costs up to hold_chars of delay before the first spoken word.
"""
import re

HIDDEN = ("think", "thinking", "reasoning", "reflection", "scratchpad", "analysis")
ALSO_HIDDEN = ("tool_call",)
MAX_TAG_LEN = 200

_TAG = re.compile(r"<(/?)([A-Za-z_][A-Za-z0-9_\-]*)((?:\s[^<>]*)?)>", re.S)


class NoThink:
    def __init__(self, mode="tags", hidden=HIDDEN, also_hidden=ALSO_HIDDEN, hold_chars=400):
        if mode not in ("tags", "prefilled", "auto"):
            raise ValueError("mode must be tags, prefilled or auto")
        self.names = tuple(n.lower() for n in tuple(hidden) + tuple(also_hidden))
        self.mode = mode
        self.hold_chars = hold_chars
        self.pending = ""
        self.depth = 1 if mode == "prefilled" else 0
        self.deciding = mode == "auto"
        self.held = []          # auto mode: plain text not yet released
        self.held_len = 0
        self.unclosed = False
        self.stray_close = False
        self.finished = False

    # ---- helpers ----
    def _hidden_tag(self, m):
        return m.group(2).lower() in self.names

    def _could_be_tag(self, rest):
        """rest starts with '<' and has no '>' yet: could more input turn it into a hidden tag?"""
        if len(rest) > MAX_TAG_LEN:
            return False
        m = re.match(r"</?([A-Za-z0-9_\-]*)(.*)\Z", rest, re.S)
        if not m:
            return False
        name, tail = m.group(1).lower(), m.group(2)
        if "<" in tail:
            return False
        if not tail:
            return any(n.startswith(name) for n in self.names)
        return name in self.names and tail[:1].isspace()

    def _out(self, text, buf):
        if not text:
            return
        if self.deciding:
            self.held.append(text)
            self.held_len += len(text)
            if self.held_len >= self.hold_chars:
                self._release(buf)
        else:
            buf.append(text)

    def _release(self, buf):
        buf.extend(self.held)
        self.held, self.held_len, self.deciding = [], 0, False

    # ---- main ----
    def feed(self, chunk):
        if self.finished:
            raise RuntimeError("feed after finish")
        self.pending += chunk
        buf = []
        while self.pending:
            if self.depth == 0:
                i = self.pending.find("<")
                if i == -1:
                    self._out(self.pending, buf)
                    self.pending = ""
                    break
                self._out(self.pending[:i], buf)
                rest = self.pending[i:]
                m = _TAG.match(rest)
                if m and self._hidden_tag(m):
                    if m.group(1):                       # closing tag while outside
                        if self.deciding:                # auto: all before it was thinking
                            self.held, self.held_len, self.deciding = [], 0, False
                        else:
                            self.stray_close = True
                    else:
                        if self.deciding:                # auto: an opening tag decides it
                            self._release(buf)
                        self.depth = 1
                    self.pending = rest[m.end():]
                    continue
                if not m and ">" not in rest and self._could_be_tag(rest):
                    self.pending = rest                  # wait for more input
                    break
                self._out("<", buf)
                self.pending = rest[1:]
            else:
                last_end = None
                for m in _TAG.finditer(self.pending):
                    if not self._hidden_tag(m):
                        continue
                    self.depth += -1 if m.group(1) else 1
                    if self.depth == 0:
                        last_end = m.end()
                        break
                if last_end is not None:
                    if self.deciding:                    # prefilled-style close seen in auto mode
                        self.held, self.held_len, self.deciding = [], 0, False
                    self.pending = self.pending[last_end:]
                    continue
                # Still inside: drop what we have, but keep a tail that may be the start of a tag.
                j = self.pending.rfind("<")
                if j != -1 and ">" not in self.pending[j:] and self._could_be_tag(self.pending[j:]):
                    self.pending = self.pending[j:]
                else:
                    self.pending = ""
                break
        return "".join(buf)

    def finish(self):
        """End of stream. Returns any last safe text."""
        if self.finished:
            return ""
        self.finished = True
        buf = []
        if self.depth > 0:
            self.unclosed = True
        # Outside a block, a held "<think about it" never became a tag: it is prose, release it.
        # A bare "<thi" at the very end is markup that never completed: drop it.
        if self.depth == 0 and self.pending:
            m = re.match(r"</?([A-Za-z0-9_\-]*)(.*)\Z", self.pending, re.S)
            if m and (m.group(2).strip() or not m.group(1)):
                self._out(self.pending, buf)
        self.pending = ""
        if self.deciding:
            self._release(buf)
        return "".join(buf)


def strip(text, **kw):
    """Whole-text version, for tests and non-streamed replies."""
    s = NoThink(**kw)
    return s.feed(text) + s.finish()


if __name__ == "__main__":
    import sys
    data = sys.stdin.read()
    sys.stdout.write(strip(data, mode=(sys.argv[1] if len(sys.argv) > 1 else "tags")))
