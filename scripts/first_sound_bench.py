"""Prompt tokens read and reused per spoken turn on the local model, over 40 scripted turns, with the faster first
sound switch (BASIL_FAST_FIRST_SOUND) off and then on.

    python -B scripts/first_sound_bench.py [--out results.json]
    python -B scripts/first_sound_bench.py --live http://127.0.0.1:11434 --model tactwell-fast [--out live.json]

Without --live nothing leaves this process: the shipping app (sample data, a throwaway data folder) answers the 40
turns in one voice session through its real local mind, but the model server is a stand-in in this process. It
answers from the script (each turn's tool and answer), calling a tool only when the request offers it (else
search_tools, else "I can't do that right now."). Tools run as stand-ins with fixed results. Every request the app
sends is kept, written out with a Qwen3-style chat template and counted with a stand-in tokenizer through one prefix
cache slot (scripts/first_sound_count.py). These are counts, not seconds.

With --live, the same requests (switch off, then on) are sent again, in order, to the model server at that address,
which must be this PC (127.0.0.1 or localhost), writing at most 48 tokens each (1 for a read-ahead). Ollama's own
reply gives the prompt tokens it read (prompt_eval_count), how long that took (prompt_eval_duration), and which tool
the real model called on each turn's first step, checked against the script. A read-ahead (switch on only) is sent
and waited for before its turn's own request, as if the person talked long enough for it to finish.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import statistics
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE))
sys.path.insert(0, str(BASE / "scripts"))

import first_sound_count as fsc  # noqa: E402

SWITCH = "BASIL_FAST_FIRST_SOUND"
MODEL = "tactwell-fast"
SESSION_ROOM = "office"
CANT = "I can't do that right now."

# (what is said, the tool that answers it or None, its arguments, the answer after the tool). Invented household.
TURNS: list[tuple[str, str | None, dict[str, Any], str]] = [
    ("Good morning.", None, {}, "Morning. It's a quiet start today."),
    ("Turn on the kitchen lights.", "set_light", {"room": "kitchen", "on": True}, "Kitchen lights are on."),
    ("Set a timer for ten minutes.", "set_timer", {"minutes": 10}, "Ten minute timer started."),
    ("What's on my list today?", "list_tasks", {}, "Three things: call the plumber, buy filters, and pay the water bill."),
    ("Add milk to my tasks.", "add_task", {"title": "Buy milk"}, "Added buy milk."),
    ("Remind me to stretch at three.", "set_reminder", {"text": "Stretch", "when": "3 PM"}, "I'll remind you at 3 PM."),
    ("How's the house looking?", "get_house_state", {}, "All doors are shut and the hallway light is on."),
    ("What should I make for dinner tonight?", None, {}, "A quick stir fry would use the peppers you have."),
    ("Turn the living room lights off.", "set_light", {"room": "living_room", "on": False}, "Living room lights are off."),
    ("What reminders do I have?", "list_reminders", {}, "One: stretch at 3 PM."),
    ("Remember that the spare key is in the blue pot.", "remember", {"fact": "Spare key is in the blue pot"},
     "Got it, the spare key is in the blue pot."),
    ("Give me one good reason to go for a run.", None, {}, "It clears your head faster than coffee."),
    ("Where did I say the spare key is?", "recall", {"query": "spare key"}, "In the blue pot."),
    ("Dim the office light to forty percent.", "set_light", {"room": "office", "brightness": 40}, "Office light is at forty percent."),
    ("Write a note that the plumber comes Friday.", "write_note", {"text": "Plumber comes Friday"}, "Noted: plumber comes Friday."),
    ("Is the front door locked?", "get_house_state", {}, "Yes, the front door is locked."),
    ("Cancel the stretch reminder.", "cancel_reminder", {"text": "Stretch"}, "Cancelled the stretch reminder."),
    ("How long should I rest between sets?", None, {}, "About two minutes for heavy sets, one for lighter ones."),
    ("Set the house to away mode.", "set_house_mode", {"mode": "away"}, "The house is in away mode."),
    ("Start a focus block for an hour.", "focus", {"minutes": 60}, "Focus block on for an hour."),
    ("Set a timer for five minutes for the tea.", "set_timer", {"minutes": 5, "label": "tea"}, "Tea timer, five minutes."),
    ("Tell me something interesting about octopuses.", None, {}, "They have three hearts and blue blood."),
    ("Add call the vet to my tasks.", "add_task", {"title": "Call the vet"}, "Added call the vet."),
    ("What's on my list now?", "list_tasks", {}, "Four things now, with call the vet at the end."),
    ("Turn on the porch light.", "set_light", {"room": "porch", "on": True}, "Porch light is on."),
    ("Explain what a heat pump does in one sentence.", None, {}, "It moves heat instead of making it."),
    ("Remind me tomorrow at eight to water the plants.", "set_reminder", {"text": "Water the plants", "when": "tomorrow 8 AM"},
     "I'll remind you tomorrow at 8 AM."),
    ("What did I ask you to remember?", "recall", {"query": "remember"}, "That the spare key is in the blue pot."),
    ("How's the house now?", "get_house_state", {}, "Away mode is on and the porch light is lit."),
    ("Set the house back to home mode.", "set_house_mode", {"mode": "home"}, "Back to home mode."),
    ("I'm tired. Anything I can skip today?", None, {}, "The filters can wait until the weekend."),
    ("Turn off the porch light.", "set_light", {"room": "porch", "on": False}, "Porch light is off."),
    ("How do I say thank you in Japanese?", None, {}, "Arigato."),
    ("Set a timer for twenty minutes.", "set_timer", {"minutes": 20}, "Twenty minute timer started."),
    ("Mark the plumber task done.", "update_task", {"title": "Call the plumber", "status": "done"}, "Marked done."),
    ("What reminders are left?", "list_reminders", {}, "Water the plants tomorrow at 8 AM."),
    ("Is it worth getting a standing desk?", None, {}, "If you sit most of the day, yes, but switch it up."),
    ("Write a note to buy furnace filters.", "write_note", {"text": "Buy furnace filters"}, "Noted."),
    ("Turn the kitchen lights off.", "set_light", {"room": "kitchen", "on": False}, "Kitchen lights are off."),
    ("Thanks, that's all for now.", None, {}, "Anytime."),
]

RESULTS: dict[str, str] = {
    "set_light": '{"ok": true, "state": "done"}',
    "set_timer": '{"ok": true, "timer_id": 7, "ends": "in a few minutes"}',
    "list_tasks": json.dumps({"tasks": [{"id": i, "title": t, "status": "open"} for i, t in enumerate(
        ["Call the plumber", "Buy furnace filters", "Pay the water bill", "Buy milk", "Call the vet"])]}),
    "add_task": '{"ok": true, "id": 12}',
    "update_task": '{"ok": true}',
    "set_reminder": '{"ok": true, "id": 3, "at": "15:00"}',
    "list_reminders": '{"reminders": [{"id": 3, "text": "Stretch", "at": "15:00"}]}',
    "cancel_reminder": '{"ok": true}',
    "get_house_state": json.dumps({"mode": "home", "doors": {"front": "locked", "back": "locked"},
                                   "lights": {"kitchen": "off", "hallway": "on", "porch": "off", "office": "on"},
                                   "temperature_f": 68}),
    "remember": '{"ok": true}',
    "recall": '{"memories": ["Spare key is in the blue pot"]}',
    "write_note": '{"ok": true, "path": "notes/placeholder-note.md"}',
    "set_house_mode": '{"ok": true}',
    "focus": '{"ok": true, "until": "in an hour"}',
}


# ------------------------------------------------------------------------------------------------ the stand-in model
_CTX = re.compile(r"^<context>.*?</context>\s*", re.S)


def _said(messages: list[dict[str, Any]]) -> tuple[str, int]:
    """The person's words this turn (without a context note) and where they are in the request."""
    for i in range(len(messages) - 1, -1, -1):
        m = messages[i]
        text = str(m.get("content") or "")
        if m.get("role") == "user" and text.strip() and not (text.startswith("<context>") and text.rstrip().endswith(
                "</context>")):
            return _CTX.sub("", text).strip(), i
    return "", -1


def _names(tools: list[dict[str, Any]] | None) -> list[str]:
    return [str((t.get("function") or {}).get("name") or "") for t in tools or []]


class StandInModel:
    """Writes the scripted reply to a request (see the module's note)."""

    def __init__(self) -> None:
        self.script = {said: (tool, args, answer) for said, tool, args, answer in TURNS}

    def reply(self, body: dict[str, Any]) -> dict[str, Any]:
        messages = body.get("messages") or []
        offered = _names(body.get("tools"))
        said, at = _said(messages)
        if said not in self.script:
            return {"role": "assistant", "content": "Okay."}
        tool, args, answer = self.script[said]
        after = messages[at + 1:]
        called = [str((c.get("function") or {}).get("name") or "") for m in after if m.get("role") == "assistant"
                  for c in m.get("tool_calls") or []]
        if tool is None or tool in called:
            return {"role": "assistant", "content": answer}
        if tool in offered:
            return {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": tool, "arguments": args}}]}
        if "search_tools" in offered and "search_tools" not in called:
            return {"role": "assistant", "content": "", "tool_calls": [
                {"function": {"name": "search_tools", "arguments": {"query": tool.replace("_", " ")}}}]}
        return {"role": "assistant", "content": CANT}


class _Resp:
    def __init__(self, status: int, payload: Any = None, lines: list[bytes] | None = None) -> None:
        self.status, self.payload, self.lines = status, payload, lines

    async def __aenter__(self) -> "_Resp":
        return self

    async def __aexit__(self, *exc: Any) -> bool:
        return False

    async def json(self, content_type: Any = None) -> Any:
        return self.payload

    async def text(self) -> str:
        return json.dumps(self.payload)

    @property
    def content(self) -> Any:
        async def gen() -> Any:
            for line in self.lines or []:
                yield line
        return gen()


class StandInServer:
    """An Ollama in this process: lists the model, says it is a Qwen3 model made with a 4,096-token context, and
    answers /api/chat with the stand-in model. Every chat request is kept, with its reply."""

    def __init__(self, model: str = MODEL) -> None:
        self.model = model
        self.brain = StandInModel()
        self.requests: list[dict[str, Any]] = []
        self.turn: int | None = None
        self.kind = "turn"

    def session(self) -> "StandInServer":
        return self

    async def __aenter__(self) -> "StandInServer":
        return self

    async def __aexit__(self, *exc: Any) -> bool:
        return False

    def get(self, url: str, timeout: Any = None) -> _Resp:
        if url.endswith("/models"):
            return _Resp(200, {"data": [{"id": self.model}]})
        if url.endswith("/api/tags"):
            return _Resp(200, {"models": [{"name": f"{self.model}:latest", "size": 2.5e9,
                                           "details": {"parameter_size": "4.0B", "family": "qwen3"}}]})
        if url.endswith("/api/ps"):
            return _Resp(200, {"models": []})
        return _Resp(404, {})

    def delete(self, url: str, json: Any = None, timeout: Any = None) -> _Resp:
        return _Resp(404, {})

    def post(self, url: str, json: Any = None, timeout: Any = None) -> _Resp:
        body = json or {}
        if url.endswith("/api/show"):
            return _Resp(200, {"parameters": "num_ctx 4096", "capabilities": ["completion", "tools"],
                               "details": {"family": "qwen3", "parameter_size": "4.0B"}})
        if url.endswith("/api/generate"):
            return _Resp(200, {})
        if not url.endswith("/api/chat"):
            return _Resp(404, {"error": "not here"})
        prefill = (body.get("options") or {}).get("num_predict") == 1
        reply = {"role": "assistant", "content": "Ok"} if prefill else (
            self.brain.reply(body) if body.get("tools") or self.kind == "turn" else
            {"role": "assistant", "content": "Okay."})
        kind = "prefill" if prefill else ("turn" if body.get("tools") else "job")
        self.requests.append({"turn": self.turn, "kind": kind, "body": body, "reply": reply})
        import json as _json

        if not body.get("stream", True):
            return _Resp(200, {"message": reply, "done": True, "done_reason": "stop"})
        lines = [{"message": {"role": "assistant", "content": w}, "done": False}
                 for w in re.findall(r"\S+\s*", reply.get("content") or "")]
        if reply.get("tool_calls"):
            lines.append({"message": {"role": "assistant", "content": "", "tool_calls": reply["tool_calls"]},
                          "done": False})
        lines.append({"message": {"role": "assistant", "content": ""}, "done": True, "done_reason": "stop"})
        return _Resp(200, None, [_json.dumps(x).encode() + b"\n" for x in lines])


# ------------------------------------------------------------------------------------------------ one run
def _settings(tmp: Path) -> Any:
    from basil.config import Settings

    s = Settings(data_dir=tmp / "data", workspace_dir=tmp / "data" / "workspace", skills_dir=tmp / "data" / "skills",
                 seed_profile=str(tmp / "no_profile.yaml"), mcp_config=str(tmp / "no_mcp.json"),
                 mindmap_seed=str(tmp / "no_mindmap.json"), home_layout=str(tmp / "no_layout.json"),
                 google_credentials=str(tmp / "no_google.json"), google_token=str(tmp / "data" / "google_token.json"),
                 garmin_tokenstore=str(tmp / "data" / "garmin"), ha_entity_map=str(tmp / "no_ha.json"),
                 tts_backend="browser", stt_backend="none", google_provider="fixture", timezone="America/Chicago",
                 web_search=False, sample_data=True,
                 local_llm_url="http://127.0.0.1:11434/v1", local_llm_model=MODEL)
    s.ensure_dirs()
    return s


async def run(on: bool, turns: list[tuple[str, str | None, dict[str, Any], str]] = TURNS,
              jobs_every: int = 0) -> dict[str, Any]:
    """The scripted turns through the app with the switch ``on`` or off: every request, and each turn's answer and
    tool calls. ``jobs_every``: after every that many turns, a short background job runs on the same model (as an
    aside or a summary would), which takes the model server's one cache slot."""
    from basil.app import BasilApp
    from basil.clock import Clock
    from basil.skills.registry import ToolResult

    from basil.brain import local_engine
    from basil.voice.pipeline import CALLED

    old, debounce = os.environ.get(SWITCH), getattr(local_engine, "PREFILL_DEBOUNCE_S", None)
    os.environ[SWITCH] = "1" if on else "0"
    local_engine.PREFILL_DEBOUNCE_S = 0.0  # each scripted turn is its own wake, minutes apart
    server = StandInServer()
    out: dict[str, Any] = {"on": on, "answers": [], "requests": server.requests}
    try:
        with tempfile.TemporaryDirectory(prefix="first-sound-bench-") as tmp:
            clock = Clock("America/Chicago")
            clock.freeze(datetime(2026, 12, 14, 13, 30, tzinfo=timezone.utc))
            app = BasilApp(_settings(Path(tmp)), None, clock=clock, background=False, mcp_config={})
            try:
                app.db.set_setting("brain.mode", "local")  # no key: what a fresh install runs on
                app.db.set_setting("brain.background", "local")
                mind = app.local_mind
                mind._session_factory = server.session

                async def execute(name: str, args: Any, ctx: Any = None) -> Any:
                    return ToolResult(RESULTS.get(name, '{"ok": true}'))

                mind.registry.execute = execute  # stand-in tools: fixed results, nothing touched
                session = f"voice:{SESSION_ROOM}"
                for i, (said, _, _, _) in enumerate(turns):
                    clock.advance(timedelta(minutes=3))
                    server.turn = i
                    prefill = getattr(mind, "prefill", None)
                    if on and callable(prefill):  # the wake word was heard: the person is still talking
                        await prefill()
                    CALLED.set(True)  # said after the wake word, like every request here
                    reply = await app.brain.ask(said, session=session, source="voice", room=SESSION_ROOM)
                    out["answers"].append({"said": said, "text": reply.text,
                                           "tools": [c["name"] for c in reply.tool_calls]})
                    if jobs_every and (i + 1) % jobs_every == 0:
                        await mind.complete("Write one short line.", "placeholder job: " + "words " * 80, 40,
                                            role="voice")
            finally:
                app.db.close()
    finally:
        if old is None:
            os.environ.pop(SWITCH, None)
        else:
            os.environ[SWITCH] = old
        if debounce is None:
            del local_engine.PREFILL_DEBOUNCE_S
        else:
            local_engine.PREFILL_DEBOUNCE_S = debounce
    return out


def counted(result: dict[str, Any]) -> list[dict[str, Any]]:
    reqs = []
    for r in result["requests"]:
        body = r["body"]
        reqs.append({"messages": body.get("messages") or [], "tools": body.get("tools") or [],
                     "reply": r["reply"], "kind": r["kind"], "turn": r["turn"]})
    return fsc.count(reqs)


def per_turn(rows: list[dict[str, Any]], n: int) -> list[dict[str, Any]]:
    """Per turn, tokens read: while the person talks (prefill), by the first request after the person stops, by the turn's later
    steps (after a tool ran), and by other jobs on the same model after the answer (an aside, a summary)."""
    out = []
    for t in range(n):
        mine = [r for r in rows if r["turn"] == t]
        steps = [r for r in mine if r["kind"] == "turn"]
        out.append({"turn": t, "during_speech": sum(r["read"] for r in mine if r["kind"] == "prefill"),
                    "first_after": steps[0]["read"] if steps else 0,
                    "first_prompt": steps[0]["prompt"] if steps else 0,
                    "later_steps": sum(r["read"] for r in steps[1:]),
                    "reused": sum(r["reused"] for r in steps),
                    "jobs": sum(r["read"] for r in mine if r["kind"] == "job"),
                    "steps": len(steps)})
    return out


def p95(values: list[float]) -> float:
    vals = sorted(values)
    return vals[max(0, -(-len(vals) * 95 // 100) - 1)] if vals else float("nan")


def summary(turns: list[dict[str, Any]]) -> dict[str, Any]:
    first = [t["first_after"] for t in turns]
    return {"first_after_p50": statistics.median(first), "first_after_p95": p95(first),
            "first_prompt_p50": statistics.median([t["first_prompt"] for t in turns]),
            "later_steps_total": sum(t["later_steps"] for t in turns),
            "turn_read_total": sum(t["first_after"] + t["later_steps"] for t in turns),
            "turn_reused_total": sum(t["reused"] for t in turns),
            "during_speech_total": sum(t["during_speech"] for t in turns),
            "jobs_total": sum(t["jobs"] for t in turns)}


# ------------------------------------------------------------------------------------------------ live
def _local_only(url: str) -> str:
    from urllib.parse import urlparse

    host = (urlparse(url).hostname or "").lower()
    if host not in ("127.0.0.1", "localhost", "::1"):
        raise SystemExit("--live takes this PC's own model server only (127.0.0.1 or localhost)")
    base = url.rstrip("/")
    return base[:-3] if base.endswith("/v1") else base


def live(url: str, model: str, result: dict[str, Any], label: str, turns: int) -> list[dict[str, Any]]:
    """The run's requests sent again to the real server, in order (see the module's note)."""
    import urllib.request

    base = _local_only(url)
    rows = []
    for r in result["requests"]:
        if r["turn"] is not None and r["turn"] >= turns:
            break
        body = dict(r["body"])
        body["model"] = model
        body["stream"] = False
        body["options"] = {**(body.get("options") or {}), "num_predict": 1 if r["kind"] == "prefill" else 48}
        req = urllib.request.Request(base + "/api/chat", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=900) as resp:  # noqa: S310 - checked to be this PC above
            got = json.loads(resp.read() or b"{}")
        calls = (got.get("message") or {}).get("tool_calls") or []
        rows.append({"mode": label, "turn": r["turn"], "kind": r["kind"],
                     "prompt_eval_count": got.get("prompt_eval_count"),
                     "prompt_eval_s": round(float(got.get("prompt_eval_duration") or 0) / 1e9, 3),
                     "tool": str(((calls[0] if calls else {}).get("function") or {}).get("name") or "")})
        print(f"{label:3s} turn {r['turn']!s:>2} {r['kind']:7s} read {got.get('prompt_eval_count')!s:>5} tokens in "
              f"{rows[-1]['prompt_eval_s']:.2f} s {rows[-1]['tool']}", flush=True)
    return rows


def live_summary(rows: list[dict[str, Any]], label: str) -> dict[str, Any]:
    firsts: dict[Any, dict[str, Any]] = {}
    for r in rows:
        if r["mode"] == label and r["kind"] == "turn" and r["turn"] not in firsts:
            firsts[r["turn"]] = r
    reads = [float(r["prompt_eval_s"]) for r in firsts.values()]
    counts = [float(r["prompt_eval_count"] or 0) for r in firsts.values()]
    right = sum(1 for t, r in firsts.items() if r["tool"] == (TURNS[t][1] or ""))
    return {"first_request_read_s_p50": round(statistics.median(reads), 2) if reads else None,
            "first_request_read_s_p95": round(p95(reads), 2) if reads else None,
            "first_request_tokens_p50": statistics.median(counts) if counts else None,
            "first_step_tool_as_scripted": f"{right} of {len(firsts)}"}


# ------------------------------------------------------------------------------------------------ main
def main() -> None:
    import logging

    logging.disable(logging.CRITICAL)  # the app's own log lines aren't the bench's output
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="")
    ap.add_argument("--live", default="", help="this PC's model server, e.g. http://127.0.0.1:11434")
    ap.add_argument("--model", default=MODEL)
    ap.add_argument("--turns", type=int, default=len(TURNS), help="with --live: the first N turns only")
    ap.add_argument("--jobs-every", type=int, default=0, help="a background job on the same model every N turns")
    args = ap.parse_args()
    report: dict[str, Any] = {"turns": len(TURNS), "tokenizer": "stand-in (scripts/first_sound_count.py)",
                              "jobs_every": args.jobs_every}
    runs = {}
    for label, on in (("off", False), ("on", True)):
        res = asyncio.run(run(on, jobs_every=args.jobs_every))
        runs[label] = res
        rows = per_turn(counted(res), len(TURNS))
        report[label] = {"summary": summary(rows), "turns": rows, "answers": res["answers"]}
    report["same_answers_and_tools"] = report["off"]["answers"] == report["on"]["answers"]
    off, on = report["off"]["summary"], report["on"]["summary"]
    print(f"{len(TURNS)} scripted voice turns, stand-in tokenizer and chat template, one prefix cache slot"
          + (f", a background job every {args.jobs_every} turns" if args.jobs_every else ""))
    print(f"{'':46s} switch off   switch on")
    for key, name in (("first_after_p50", "1st step: read after the person stops, p50"),
                      ("first_after_p95", "1st step: read after the person stops, p95"),
                      ("first_prompt_p50", "1st step: prompt length, p50"),
                      ("later_steps_total", "later steps (after a tool): read"),
                      ("turn_read_total", "all steps: read"),
                      ("turn_reused_total", "all steps: reused from the cache"),
                      ("during_speech_total", "read while the person talks (prefill)"),
                      ("jobs_total", "other jobs after the answer: read")):
        print(f"{name:46s} {off[key]:>10} {on[key]:>11}")
    print("same answers and tool calls, off and on:", report["same_answers_and_tools"])
    if args.live:
        rows = (live(args.live, args.model, runs["off"], "off", args.turns)
                + live(args.live, args.model, runs["on"], "on", args.turns))
        report["live"] = {"rows": rows, "off": live_summary(rows, "off"), "on": live_summary(rows, "on")}
        print("live, first step of each turn, off:", report["live"]["off"])
        print("live, first step of each turn, on: ", report["live"]["on"])
    if args.out:
        Path(args.out).write_text(json.dumps(report, indent=1, sort_keys=True) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
