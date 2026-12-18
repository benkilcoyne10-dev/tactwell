"""What to do when the local model fails a tool call twice or runs out of time. Standard library only.

The rules are in POLICY.md. In short, after a failure the next step is, in this order:

  1. retry      the first bad tool call gets one retry, with the guard's note on what was wrong
  2. smaller    then a smaller job: fewer tools, only the first step, or the smaller local model after a timeout
  3. cloud      only if the user turned the cloud option on, a key is saved, the computer is online and the turn
                carries nothing private; and, unless they chose "always", only after they say yes to this turn
  4. ask        otherwise ask the user to say it another way, with up to three choices when there are some

Nothing here sends anything. send_to_cloud() refuses unless it is handed the Consent that decide() made for that
exact turn, and the caller does the sending. Every cloud use is logged and shown to the user.

    python fallback.py --demo        walk through each branch with made-up turns
"""
import argparse
import hashlib
import json
import re
import sys
import time

# BEGIN NAME
APP_NAME = "Tactwell"
# END NAME

RETRY, SMALLER, ASK_CLOUD, CLOUD, ASK_USER, GIVE_UP = "retry", "smaller", "ask_cloud", "cloud", "ask_user", "give_up"
FAILURES = ("bad_call", "timeout", "error")
MAX_FAILURES = 2
PRIVATE_TOOLS = {"get_health_summary"}                  # results never go to the cloud
PRIVATE_WORDS = re.compile(r"\b(health|heart|sleep|steps|weight|blood|medic\w*|doctor|password|pin|code)\b", re.I)

DEFAULT_SETTINGS = {
    "cloud": "off",          # off | ask | always   (the user's choice; off out of the box)
    "cloud_key_saved": False,
    "online": True,
    "smaller_model": None,   # the tier's small model tag, from the router, if the turn used the large one
}


class Consent:
    """Made only by decide() for one turn: after the user's yes (ask) or because they chose always.
    It names the turn, so it can't be reused for another one."""

    def __init__(self, turn_id, digest, how):
        self.turn_id, self.digest, self.how = turn_id, digest, how


class NoConsent(PermissionError):
    pass


def settings_with_defaults(settings):
    s = dict(DEFAULT_SETTINGS)
    s.update(settings or {})
    if s["cloud"] not in ("off", "ask", "always"):
        s["cloud"] = "off"   # an unknown value is treated as off
    return s


def is_private(turn):
    """A turn is private if it offers or used a private tool, or the user's words touch private topics."""
    if PRIVATE_TOOLS & set(turn.get("tools", [])):
        return True
    if PRIVATE_TOOLS & {r.get("tool") for r in turn.get("results", [])}:
        return True
    return bool(PRIVATE_WORDS.search(turn.get("text", "")))


def cloud_payload(turn):
    """The least the cloud model needs: the user's words and the offered tools' names. No history, memory,
    device list, tool results, file paths or settings."""
    return {"text": turn["text"], "tools": sorted(t for t in turn.get("tools", []) if t not in PRIVATE_TOOLS)}


def digest(payload):
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def cloud_blockers(turn, s):
    """Why the cloud can't be used for this turn (empty when it can)."""
    why = []
    if s["cloud"] == "off":
        why.append("the cloud option is off")
    if not s["cloud_key_saved"]:
        why.append("no cloud key is saved")
    if not s["online"]:
        why.append("the computer is offline")
    if is_private(turn):
        why.append("the turn has private data")
    return why


def smaller_job(turn, failure):
    """A smaller version of the turn, or None if it can't be made smaller."""
    if turn.get("narrowed"):
        return None
    if failure == "timeout" and turn.get("model") and turn.get("smaller_model") and \
            turn["smaller_model"] != turn["model"]:
        return {"change": "model", "model": turn["smaller_model"],
                "say": "That took too long, so I'm trying a smaller model."}
    steps = turn.get("steps") or []
    if len(steps) > 1:
        return {"change": "first_step", "text": steps[0],
                "say": "I'll do this one step at a time, starting with: %s." % steps[0]}
    tools = turn.get("tools") or []
    if len(tools) > 1 and turn.get("best_tool") in tools:
        return {"change": "one_tool", "tools": [turn["best_tool"]], "say": None}
    return None


# E2E FIX 3: an answer with no tool call and no words is a failure to retry, not a reply to speak.
def answer_failure(calls, content):
    """The failure kind for an answer that passed the guard but can't be used, else None."""
    if not calls and not (content or "").strip():
        return "error"
    return None


def ask_user_text(turn):
    choices = list(turn.get("choices") or [])[:3]
    if choices:
        return {"question": "I couldn't do that. Did you mean one of these?", "choices": choices}
    return {"question": "I couldn't work that out. Could you say it another way?", "choices": []}


def decide(turn, history, settings=None, user_said_yes=False, user_said_no=False):
    """The next step after a failure.

    turn: id, text, tools (names offered), model, smaller_model, steps (if split), best_tool, choices, narrowed
    history: this turn's attempts so far, each "ok" or one of FAILURES (the newest last)
    user_said_yes / user_said_no: the user's answer to the cloud question for this turn (their own tap or words)
    Returns {"action": ..., ...}. A cloud action carries a Consent; nothing is sent here.
    """
    s = settings_with_defaults(settings)
    if not history or history[-1] == "ok":
        return {"action": "done"}
    last = history[-1]
    if last not in FAILURES:
        raise ValueError("unknown attempt result %r" % last)
    fails = sum(1 for h in history if h in FAILURES)
    if fails > 6:
        return {"action": GIVE_UP, "say": "Sorry, I couldn't do that. Nothing was changed."}
    if last == "bad_call" and fails == 1:
        return {"action": RETRY, "say": None}
    if last == "error" and fails == 1:
        return {"action": RETRY, "say": None}
    if last == "timeout" and fails == 1 and not smaller_job(
            dict(turn, smaller_model=turn.get("smaller_model", s["smaller_model"])), last):
        return {"action": RETRY, "say": None}   # E2E FIX 2: a first timeout is often a cold model load; try once more
    if last == "timeout" or fails >= MAX_FAILURES:
        job = smaller_job(dict(turn, smaller_model=turn.get("smaller_model", s["smaller_model"])), last)
        if job:
            return dict({"action": SMALLER}, **job)
        blockers = cloud_blockers(turn, s)
        if user_said_no:
            blockers.append("the user said no")
        if not blockers:
            payload = cloud_payload(turn)
            if s["cloud"] == "always" or user_said_yes:
                how = "always" if s["cloud"] == "always" and not user_said_yes else "yes"
                return {"action": CLOUD, "payload": payload,
                        "consent": Consent(turn["id"], digest(payload), how),
                        "say": "The local model couldn't do this, so I used your cloud model. It got: \"%s\"."
                               % payload["text"]}
            return {"action": ASK_CLOUD, "payload": payload,
                    "say": "The local model couldn't do this. Send just these words to your cloud model? \"%s\""
                           % payload["text"], "choices": ["Send it", "No"]}
        out = dict({"action": ASK_USER, "cloud_not_used": blockers}, **ask_user_text(turn))
        return out
    return {"action": RETRY, "say": None}


def send_to_cloud(payload, consent, turn_id, log, send):
    """Hand payload to send() only with the Consent made for this turn and this exact payload.
    log: a list that gets one line per send (shown to the user). send: the caller's function."""
    if not isinstance(consent, Consent):
        raise NoConsent("No consent for a cloud send.")
    if consent.turn_id != turn_id:
        raise NoConsent("That consent was for another turn.")
    if consent.digest != digest(payload):
        raise NoConsent("The words to send changed after the user saw them.")
    log.append({"when": time.strftime("%Y-%m-%dT%H:%M:%S"), "turn": turn_id, "how": consent.how,
                "sent": payload})
    return send(payload)


def demo():
    base = {"id": "t1", "text": "Turn the porch light on and lock the back door",
            "tools": ["control_device", "set_reminder", "add_task"], "steps": ["Turn the porch light on",
                                                                            "lock the back door"],
            "best_tool": "control_device", "choices": ["Porch light on", "Back door lock"]}
    runs = [("first bad call", base, ["bad_call"], {}),
            ("second bad call, can split", base, ["bad_call", "bad_call"], {}),
            ("after narrowing, cloud off", dict(base, narrowed=True), ["bad_call", "bad_call"], {}),
            ("cloud set to ask", dict(base, narrowed=True), ["bad_call", "bad_call"],
             {"cloud": "ask", "cloud_key_saved": True}),
            ("private turn, cloud always", dict(base, narrowed=True, text="How did I sleep?"),
             ["timeout", "timeout"], {"cloud": "always", "cloud_key_saved": True})]
    for label, turn, hist, s in runs:
        d = decide(turn, hist, s)
        d.pop("consent", None)
        print("%-28s -> %s" % (label, json.dumps(d)))


def main(argv=None):
    p = argparse.ArgumentParser(description=APP_NAME + " fallback policy")
    p.add_argument("--demo", action="store_true")
    a = p.parse_args(argv)
    if a.demo:
        demo()
        return 0
    p.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
