"""D12-4: every way a voice turn can fail maps to exactly one short fallback, and no failure ends in silence.

A voice turn moves through these states:

    idle -> listening -> transcribing -> thinking -> acting -> speaking -> done

Each state has the failures that can happen in it. Each failure has one fallback line, spoken or shown.
Where the line goes depends on what still works:

    speaker  -> say it (and show it)
    screen   -> show it on screen
    toast    -> a system notification
    nothing  -> keep it, and show it the next time the window opens (the "later" queue)

    python voicefail.py              print the failure table
    python voicefail.py --check      check every failure against every mix of working outputs

Standard library only. No audio is played; outputs are returned as data for the app to deliver.
"""
import argparse
import itertools
import json
import sys

STATES = ("idle", "listening", "transcribing", "thinking", "acting", "speaking", "done")

# failure -> (state it happens in, fallback line, where it must not go)
# "avoid" lists outputs that are the broken part, so the line never goes through them.
FAILURES = {
    "no_mic":          ("listening", "I can't hear you. No microphone is connected.", ()),
    "mic_busy":        ("listening", "Another app is using the microphone.", ()),
    "mic_blocked":     ("listening", "Microphone access is off for this app.", ()),
    "wake_no_command": ("listening", "Sorry, I didn't catch that.", ()),
    "empty_transcript": ("transcribing", "Sorry, I didn't catch that. Try again?", ()),
    "unclear_transcript": ("transcribing", "I wasn't sure what you said. Try again?", ()),
    "stt_crash":       ("transcribing", "Speech recognition stopped. Please try again.", ()),
    "model_timeout":   ("thinking", "That took too long. Nothing was changed.", ()),
    "model_error":     ("thinking", "Something went wrong. Nothing was changed.", ()),
    "model_offline":   ("thinking", "The local model isn't running. Nothing was changed.", ()),
    "tool_error":      ("acting", "I couldn't {what}. Nothing else was changed.", ()),
    "tool_refused":    ("acting", "I need your OK before I {what}. It's {where}.", ()),
    "tool_partial":    ("acting", "I did {done}, but not {what}.", ()),
    "tts_fail":        ("speaking", "My voice isn't working. The answer is {where}.", ("speaker",)),
    "speaker_gone":    ("speaking", "The speaker disconnected. The answer is {where}.", ("speaker",)),
}

OUTPUTS = ("speaker", "screen", "toast")
MAX_WORDS = 12
NEEDS = {"tool_error": ("what",), "tool_refused": ("what",), "tool_partial": ("done", "what")}
PLACEHOLDER = {"what": "do that", "done": "part of it"}
DEFAULTS = {"tool_partial": {"what": "the rest"}}
# where a line that points somewhere else says it went, by the output that carries it
WHERE = {"screen": "on screen", "toast": "in a notification", "later": "saved for later",
         "speaker": "on screen"}


class Turn:
    """One voice turn. Feed it events; read .outputs at the end.

    Events: wake, heard(text), understood, acted, spoke, fail(kind, **details).
    """

    def __init__(self, working=OUTPUTS):
        self.state = "idle"
        self.working = set(working)
        self.outputs = []          # [{"via": ..., "text": ..., "kind": ...}]
        self.failures = []
        self.reply = None

    # ---- normal path ----
    def wake(self):
        self._expect("idle")
        self.state = "listening"

    def heard(self, text):
        self._expect("listening")
        self.state = "transcribing"
        if not (text or "").strip():
            return self.fail("empty_transcript")
        self.state = "thinking"

    def understood(self, reply, acts=False):
        self._expect("thinking")
        self.reply = reply
        self.state = "acting" if acts else "speaking"

    def acted(self):
        self._expect("acting")
        self.state = "speaking"

    def spoke(self):
        self._expect("speaking")
        self._deliver(self.reply or "Done.", "reply", avoid=())
        self.state = "done"

    def timeout_waiting(self):
        """No words came after the wake word."""
        self._expect("listening")
        return self.fail("wake_no_command")

    # ---- failures ----
    def fail(self, kind, **details):
        if kind not in FAILURES:
            raise ValueError("unknown failure %r" % kind)
        where, line, avoid = FAILURES[kind]
        if where != self.state:
            raise ValueError("%s can't happen while %s" % (kind, self.state))
        self.failures.append(kind)
        where = None
        if kind in ("tts_fail", "speaker_gone"):
            self.working.discard("speaker")
            # the answer still reaches them, in full
            where = self._deliver(self.reply or "", "reply", avoid=("speaker",))["via"]
        if kind == "tool_refused":                # the OK question needs a button: screen first
            where = self._deliver("Allow: %s?" % details.get("what", PLACEHOLDER["what"]), "ask",
                                  avoid=("speaker",))["via"]
        self._deliver(fill(line, details, kind, where), kind, avoid=avoid)
        self.state = "done"
        return self.outputs[-1]

    def delivery_failed(self):
        """The last output didn't play or show (for example the speaker dropped while saying it).
        It goes again through the next output that works, so it is never lost."""
        last = self.outputs[-1]
        self.working.discard(last["via"])
        out = self._deliver(last["text"], last["kind"], avoid=(last["via"],))
        out["retry_of"] = last["via"]
        return out

    # ---- delivery ----
    def _deliver(self, text, kind, avoid):
        usable = [o for o in OUTPUTS if o in self.working and o not in avoid]
        via = usable[0] if usable else "later"
        out = {"via": via, "text": text, "kind": kind}
        if via == "speaker" and "screen" in self.working:
            out["also_shown"] = True
        self.outputs.append(out)
        return out

    def _expect(self, state):
        if self.state != state:
            raise ValueError("expected %s, the turn is %s" % (state, self.state))


def fill(line, details, kind=None, where=None):
    vals = dict(PLACEHOLDER)
    vals.update(DEFAULTS.get(kind, {}))
    vals.update({k: str(v) for k, v in details.items() if k in PLACEHOLDER})
    vals["where"] = WHERE.get(where or "screen")
    return line.format(**vals)


def word_count(text):
    return len(text.split())


def path_to(state):
    """Events that bring a fresh turn to the given state."""
    t = []
    order = {"listening": ["wake"], "transcribing": ["wake"],
             "thinking": ["wake", ("heard", "turn on the light")],
             "acting": ["wake", ("heard", "turn on the light"), ("understood", "Done.", True)],
             "speaking": ["wake", ("heard", "what time is it"), ("understood", "It's 9 o'clock.")]}
    return order.get(state, t)


def run_failure(kind, working, **details):
    """A turn that fails with kind while the given outputs work. Returns the Turn."""
    turn = Turn(working)
    for step in path_to(FAILURES[kind][0]):
        if step == "wake":
            turn.wake()
        else:
            getattr(turn, step[0])(*step[1:])
    if FAILURES[kind][0] == "transcribing":
        turn.state = "transcribing"           # the words came in but couldn't be used
    turn.fail(kind, **details)
    return turn


def check():
    """Every failure x every mix of working outputs: never silent, one fallback line, short enough."""
    problems = []
    for kind in FAILURES:
        for n in range(len(OUTPUTS) + 1):
            for working in itertools.combinations(OUTPUTS, n):
                t = run_failure(kind, working)
                lines = [o for o in t.outputs if o["kind"] == kind]
                if len(lines) != 1:
                    problems.append("%s %s: %d fallback lines" % (kind, working, len(lines)))
                if not t.outputs:
                    problems.append("%s %s: silent" % (kind, working))
                for o in lines:
                    if "{" in o["text"]:
                        problems.append("%s: unfilled %s" % (kind, o["text"]))
                    pointed = [w for v, w in WHERE.items() if w in o["text"] and v != "speaker"]
                    if pointed and not any(x["via"] in [v for v, w in WHERE.items() if w in pointed]
                                           for x in t.outputs if x["kind"] != kind):
                        problems.append("%s %s: says %r but nothing went there" % (kind, working, pointed))
                    if o["via"] == "speaker" and kind in ("tts_fail", "speaker_gone"):
                        problems.append("%s: said through the broken speaker" % kind)
                    if word_count(o["text"]) > MAX_WORDS:
                        problems.append("%s: %d words" % (kind, word_count(o["text"])))
                if t.state != "done":
                    problems.append("%s %s: ended in %s" % (kind, working, t.state))
    return problems


def main(argv=None):
    ap = argparse.ArgumentParser(description="Voice turn failures and their fallback lines")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    if a.check:
        p = check()
        n = len(FAILURES) * 2 ** len(OUTPUTS)
        print("%d failures x %d output mixes = %d turns checked, %d problems" % (len(FAILURES), 2 ** len(OUTPUTS),
                                                                               n, len(p)))
        for x in p:
            print("  " + x)
        return 1 if p else 0
    if a.json:
        print(json.dumps({k: {"state": v[0], "line": v[1]} for k, v in FAILURES.items()}, indent=1))
        return 0
    for k, (state, line, _) in FAILURES.items():
        print("%-19s %-13s %s" % (k, state, fill(line, {}, k)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
