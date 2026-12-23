"""Basil's backup brain: a small model on this PC that keeps him talking when Claude can't be reached.

Claude is Basil's mind. The user asked that Basil not stop working if Claude ever can't be used, so a turn
that can't reach Claude (no API key, the key refused, the API account out of credit, no internet, Anthropic down
after its retries) is answered by Phi-3.5-mini running here through onnxruntime-genai instead of failing.

It never pretends to be more than it is:
* the first backup answer in a conversation says so, and every one is marked in the chat;
* it has no tools at all: it can't send, change the house or the PC, set anything, or look anything up;
* it answers only from what Basil hands it each turn (the time, his calendar and trip, the memories that came up)
  and the conversation so far, and says plainly when it doesn't know.

Everything deterministic keeps working without either brain: reminders and timers, protocols, the voice
commands, the travel card, push notifications, the scorecard. Model: ``models/phi-3.5-mini-int4`` beside the
code (or ``BASIL_BACKUP_MODEL``), loaded on first use.
"""
from __future__ import annotations

from ..cos._extra import extra
from ..localpack import L

import asyncio
import logging
import os
import re
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Awaitable, Callable

log = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DIR = ROOT / "models" / "phi-3.5-mini-int4"
MAX_NEW = {"voice": 140, "chat": 260}
HISTORY_CHARS = 2400
CONTEXT_CHARS = 2400

UNREACHABLE_TYPES = {"APIConnectionError", "APITimeoutError", "AuthenticationError", "PermissionDeniedError",
                     "InternalServerError", "RateLimitError", "OverloadedError", "ServiceUnavailableError",
                     "ClaudeUnavailable"}
UNREACHABLE_STATUS = {401, 403, 429, 500, 502, 503, 504, 529}
# an error sent inside a reply stream arrives with status 200: only its body says what happened
UNREACHABLE_BODIES = {"overloaded_error", "api_error", "rate_limit_error"}


class ClaudeUnavailable(RuntimeError):
    """Claude can't be used for this turn (for example, no API key is set)."""


def claude_unreachable(exc: BaseException) -> bool:
    """True when the failure means Claude can't be reached or used right now (not a bug in Basil's turn)."""
    if type(exc).__name__ in UNREACHABLE_TYPES:
        return True
    status = getattr(exc, "status_code", None)
    if status in UNREACHABLE_STATUS:
        return True
    body = getattr(exc, "body", None)
    error = body.get("error") if isinstance(body, dict) else None
    if isinstance(error, dict) and error.get("type") in UNREACHABLE_BODIES:
        return True
    # a connection lost mid-stream raises the HTTP library's own error (httpx or httpx2)
    if any(c.__name__ == "TransportError" and c.__module__.startswith("httpx") for c in type(exc).__mro__):
        return True
    text = str(exc).lower()
    if status == 400 and ("credit balance" in text or "billing" in text or "plans & billing" in text):
        return True
    return isinstance(exc, (ConnectionError, TimeoutError))


class LocalTrouble(RuntimeError):
    """The model on this PC couldn't answer. The text is for the user as it stands."""


def local_trouble(exc: BaseException) -> str:
    """What is wrong with the model on this PC and what to do about it; "" when it isn't one of the known ones."""
    text = str(exc).lower()
    if "memory" in text:
        return "This PC doesn't have enough free memory for its AI model right now. Close a few programs, then ask again."
    if "not found" in text:
        return "The AI model is missing from this PC. Open Settings and press Check under \"Runs on this PC\"."
    if isinstance(exc, TimeoutError):
        return "The AI model on this PC took too long. Ask again in a minute."
    if isinstance(exc, ConnectionError) or type(exc).__name__.startswith(("ClientConnect", "ServerDisconnected")):
        return "The AI model on this PC isn't running. Open Ollama, then ask again."
    return ""


def reason(exc: BaseException | None) -> str:
    """Why Claude isn't answering, in a few plain words."""
    if exc is None:
        return "Claude isn't reachable"
    name, status, text = type(exc).__name__, getattr(exc, "status_code", None), str(exc).lower()
    if name == "ClaudeUnavailable":
        return str(exc) or "Claude isn't set up"
    if status == 400 or "credit" in text or "billing" in text:
        return "the Anthropic account is out of credit"
    if status in (401, 403) or name in ("AuthenticationError", "PermissionDeniedError"):
        return "the Anthropic API key was refused"
    if status == 429 or name == "RateLimitError":
        return "Claude is rate-limiting me"
    if name in ("APIConnectionError", "APITimeoutError") or isinstance(exc, (ConnectionError, TimeoutError)):
        return "I can't reach the internet"
    return "Claude is down right now"


SYSTEM = (
    "You are Basil, the user's personal assistant and friend: calm, warm, brief, never naggy. You're running on "
    "a small backup model on the user's laptop because Claude, your usual mind, can't be reached, so you can't take "
    "actions: you can't send, set, book or change anything. Basil has already looked up what the question needs "
    "(weather, calendar, flights, reminders and more) and it's in the facts given with the question; those facts "
    "are current, so answer from them directly and with confidence. Read times, durations and dates exactly as the "
    "facts state them; don't calculate new ones. If the facts and the conversation don't cover something, say you "
    "don't know it right now. Never invent facts, times, numbers, names or events. Talk to the user as 'you'.")
VOICE_RULE = " You are speaking out loud: one to three short sentences, no lists, no markdown, no emoji."
CHAT_RULE = " Keep it short: a few sentences, plain text."


def phi35_prompt(system: str, turns: list[tuple[str, str]], user: str) -> str:
    """Phi-3.5's chat format."""
    parts = [f"<|system|>\n{system}<|end|>\n"]
    for role, text in turns:
        tag = "user" if role == "user" else "assistant"
        parts.append(f"<|{tag}|>\n{text}<|end|>\n")
    parts.append(f"<|user|>\n{user}<|end|>\n<|assistant|>\n")
    return "".join(parts)


Streamer = Callable[[str, int, Callable[[str], None]], str]  # (prompt, max_new, on_piece) -> full text

# ---------------------------------------------------------------------- looking things up for it
# A small model picks tools badly and does arithmetic worse (asked about the O'Hare layover it said 8 h 45 min; it
# was 3 h 8 min), so it never calls tools itself. Basil runs the read-only lookups the question points at and hands
# the results over, with times and gaps worked out in code; the model only has to read them out.
LOOKUPS: list[tuple[re.Pattern[str], list[tuple[str, dict[str, Any]]]]] = [
    (re.compile(r"weather|rain|snow|cold|warm|hot\b|temperature|forecast|wind|umbrella|jacket|coat|icy|roads", re.I),
     [("local_weather", {})]),
    (re.compile(r"calendar|schedule|meeting|appointment|today|tonight|tomorrow|busy|free time|event|plans?\b", re.I),
     [("calendar_events", {"offset_days": 0}), ("calendar_events", {"offset_days": 1})]),
    (re.compile(r"remind|timer|alarm", re.I), [("list_reminders", {})]),
    (re.compile(r"package|deliver|order|amazon|shipping|arriving", re.I), [("packages", {})]),
    (re.compile(r"e-?mail|inbox|\bmail\b|wrote|replied|reply", re.I), [("email_summary", {})]),
    (re.compile(r"\btasks?\b|to-?do|\bowe\b|promise|follow.?up", re.I), [("list_tasks", {}), ("list_open_loops", {})]),
    (re.compile(r"\bkpis?\b|scorecard|how am i doing|on track|goals?\b", re.I), [("kpi_scorecard", {})]),
    (re.compile(r"sleep|recover|readiness|steps|hrv|heart rate|train|workout|gym|lift", re.I), [("health_summary", {})]),
    (re.compile(r"moving|move-?in|fresh start|checklist|launch", re.I), [("fresh_start_list", {})]),
    (re.compile(r"habit|streak", re.I), [("habit_list", {})]),
    (re.compile(r"class|course|assignment|homework|\bdue\b", re.I), [("coursework_due", {})]),
] + list(extra("backup.rules", ()))
TRAVEL = re.compile(L(r"flight|fly|plane|land|layover|connection|airport|trip|gate|board|depart|arriv|o'?hare|"
                    r"homecity|springfield|chicago"), re.I)
FACT_CHARS = 500  # per lookup: enough to answer from, short enough that the CPU reads it quickly
FACTS_TOTAL = 1800
ASKING = re.compile(r"\?|^\s*(what|when|where|who|which|how|is|are|am|do|does|did|will|would|can|could|should|"
                    r"any|tell me|check|show me|what's|whats|when's|where's)\b", re.I)
CANT_CHECK = "I can't check that right now, and I won't guess. Ask me again in a bit."


def needs_lookup(question: str) -> bool:
    """A question that only real data can answer (a time, the weather, what's due), not small talk."""
    if not ASKING.search(question):
        return False
    return bool(TRAVEL.search(question)) or any(p.search(question) for p, _ in LOOKUPS)


async def facts_for(question: str, registry: Any, trip: Callable[[], Awaitable[str]] | None = None,
                    timeout_s: float = 6.0) -> str:
    """The read-only lookups this question points at, run by Basil (never by the model), as plain facts."""
    from ..skills.registry import ToolContext

    wanted: list[tuple[str, dict[str, Any]]] = []
    for pattern, calls in LOOKUPS:
        if pattern.search(question):
            wanted.extend(c for c in calls if c not in wanted)
    ctx = ToolContext(session="backup", source="backup", user_text="")

    async def one(name: str, args: dict[str, Any]) -> str:
        if registry.get(name) is None:
            return ""
        try:
            result = await asyncio.wait_for(registry.execute(name, args, ctx), timeout_s)
        except Exception:  # noqa: BLE001 - a lookup that fails is just left out
            return ""
        if result.is_error or not result.content:
            return ""
        label = name.replace("_", " ") + (f" ({args['offset_days'] and 'tomorrow' or 'today'})" if "offset_days" in args else "")
        return f"{label}: {' '.join(result.content.split())[:FACT_CHARS]}"

    jobs = [one(n, a) for n, a in wanted[:5]]
    if trip is not None and TRAVEL.search(question):
        async def trip_line() -> str:
            try:
                return await asyncio.wait_for(trip(), timeout_s)
            except Exception:  # noqa: BLE001
                return ""
        jobs.insert(0, trip_line())
    found = [f for f in await asyncio.gather(*jobs) if f]
    out, used = [], 0
    for fact in found:
        if used + len(fact) > FACTS_TOTAL:
            break
        out.append(fact)
        used += len(fact)
    return "\n".join(out)


def _clock(moment: datetime) -> str:
    return moment.strftime("%I:%M %p").lstrip("0")


def trip_text(legs: list[dict[str, Any]]) -> str:
    """Flight legs as plain facts, with each layover and every date worked out (so nothing is left to the model)."""
    if not legs:
        return ""
    parts = []
    previous_end: datetime | None = None
    previous_to = ""
    for leg in legs:
        start, end = datetime.fromisoformat(leg["start"]), datetime.fromisoformat(leg["end"])
        if previous_end is not None:
            gap = int((start - previous_end).total_seconds() // 60)
            if gap > 0:
                parts.append(f"Layover at {previous_to}: {gap // 60} h {gap % 60} min.")
        src, dst = leg.get("from") or {}, leg.get("to") or {}
        same_day = end.date() == start.date()
        parts.append(f"{leg.get('flight') or 'Flight'} {src.get('name', '?')} ({src.get('code', '?')}) to "
                     f"{dst.get('name', '?')} ({dst.get('code', '?')}): departs {start:%A %B} {start.day} at "
                     f"{_clock(start)}, arrives {'' if same_day else f'{end:%A %B} {end.day} at '}{_clock(end)}.")
        previous_end, previous_to = end, dst.get("name", "the airport")
    return "Flights: " + " ".join(parts)


def ort_genai_streamer(model_dir: str) -> Streamer:
    """Token-by-token generation over an onnxruntime-genai model folder (blocking; run it in a thread)."""
    import onnxruntime_genai as og  # type: ignore[import-not-found]

    model = None
    try:  # 8 threads, like the voice: the low-power cores only slow the rest down
        config = og.Config(model_dir)
        config.overlay('{"model": {"decoder": {"session_options": {"intra_op_num_threads": 8}}}}')
        model = og.Model(config)
    except Exception:  # noqa: BLE001 - an engine without overlays: its own defaults
        model = og.Model(model_dir)
    tokenizer = og.Tokenizer(model)
    lock = threading.Lock()

    def generate(prompt: str, max_new: int, on_piece: Callable[[str], None]) -> str:
        with lock:  # one answer at a time on the CPU
            tokens = tokenizer.encode(prompt)
            params = og.GeneratorParams(model)
            params.set_search_options(max_length=len(tokens) + max_new, do_sample=False)
            gen = og.Generator(model, params)
            gen.append_tokens(tokens)
            stream = tokenizer.create_stream()
            out: list[str] = []
            produced = 0
            while not gen.is_done() and produced < max_new:
                gen.generate_next_token()
                piece = stream.decode(int(gen.get_next_tokens()[0]))
                produced += 1
                if piece:
                    out.append(piece)
                    on_piece(piece)
            return "".join(out)

    return generate


class BackupBrain:
    def __init__(self, bus: Any, model_dir: str | Path | None = None, streamer: Streamer | None = None) -> None:
        self.bus = bus
        path = Path(model_dir or os.environ.get("BASIL_BACKUP_MODEL") or DEFAULT_DIR)
        self.model_dir = path if path.is_absolute() else ROOT / path
        self._streamer = streamer
        self._loading: asyncio.Task[Any] | None = None
        self.lookups: Callable[[str], Awaitable[str]] | None = None  # set by the app: Basil looks things up for it
        self.error = ""
        self.stats = {"answers": 0, "last_at": 0.0, "last_reason": "", "ms_total": 0}

    @property
    def ready(self) -> bool:
        """The model is on disk and the engine is installed (loading happens on first use)."""
        if self._streamer is not None:
            return True
        if not (self.model_dir / "genai_config.json").is_file():
            return False
        try:
            import importlib.util

            return importlib.util.find_spec("onnxruntime_genai") is not None
        except Exception:  # noqa: BLE001
            return False

    async def load(self) -> Streamer:
        if self._streamer is None:
            started = time.perf_counter()
            try:
                self._streamer = await asyncio.to_thread(ort_genai_streamer, str(self.model_dir))
            except Exception as exc:
                self.error = f"{type(exc).__name__}: {exc}"[:200]
                raise
            log.info("backup brain loaded from %s in %.1fs", self.model_dir.name, time.perf_counter() - started)
        return self._streamer

    async def answer(self, text: str, *, session: str, source: str, context: str = "",
                     history: list[tuple[str, str]] | None = None, first: bool = False, why: str = "") -> str:
        """Answer one turn, streaming the words on the bus like Claude's (so voice speaks them as they come)."""
        streamer = await self.load()
        facts = ""
        if self.lookups is not None:  # what the question needs, looked up by Basil (read-only)
            try:
                facts = await asyncio.wait_for(self.lookups(text), 10.0)
            except Exception:  # noqa: BLE001 - no lookups: answer from what's already here
                facts = ""
            if facts:
                context = f"{context}\n\n{facts}".strip()
            elif needs_lookup(text):
                # the question needs real data and none came back: say so in code, never let the model fill the gap
                # (it once gave a 3:45 PM landing for a flight landing at 12:16 AM)
                return await self._say_plainly(CANT_CHECK, session=session, first=first, why=why)
        voice = source == "voice"
        system = SYSTEM + (VOICE_RULE if voice else CHAT_RULE)
        turns = _trim(history or [], HISTORY_CHARS)
        # the facts sit right beside the question: a small model uses them far more reliably there
        asked = text.strip()
        if context:
            asked = f"Facts from Basil's records (current):\n{context[-CONTEXT_CHARS:]}\n\nThe user asks: {asked}"
        prompt = phi35_prompt(system, turns, asked)
        loop = asyncio.get_running_loop()
        pieces: asyncio.Queue[str | None] = asyncio.Queue()
        note = ""
        if first:  # say it once per conversation, plainly, before the answer
            note = (f"Quick note: {why or 'Claude is unreachable'}, so I'm on my backup brain: slower, and I can't do "
                    "things for you until Claude's back. ")
            await self.bus.publish("brain.text", {"session": session, "delta": note})

        dropped = threading.Event()

        def on_piece(piece: str) -> None:
            if dropped.is_set():  # nobody is waiting: raising ends the run and frees the model for the next one
                raise RuntimeError("the turn was dropped")
            loop.call_soon_threadsafe(pieces.put_nowait, piece)

        started = time.perf_counter()
        job = loop.run_in_executor(None, streamer, prompt, MAX_NEW["voice" if voice else "chat"], on_piece)
        job.add_done_callback(lambda f: (f.cancelled() or f.exception(), pieces.put_nowait(None)))
        try:
            while True:
                piece = await pieces.get()
                if piece is None:
                    break
                await self.bus.publish("brain.text", {"session": session, "delta": piece})
        finally:
            dropped.set()
        body = (await job).strip()
        self.stats["answers"] += 1
        self.stats["last_at"] = time.time()
        self.stats["last_reason"] = why
        self.stats["ms_total"] += round((time.perf_counter() - started) * 1000)
        return (note + (body or "I'm not sure. Ask me again once Claude is back.")).strip()

    async def _say_plainly(self, text: str, *, session: str, first: bool, why: str) -> str:
        """An answer written in code, not by the model, streamed like any other so voice speaks it."""
        note = (f"Quick note: {why or 'Claude is unreachable'}, so I'm on my backup brain: slower, and I can't do "
                "things for you until Claude's back. ") if first else ""
        out = note + text
        await self.bus.publish("brain.text", {"session": session, "delta": out})
        self.stats["answers"] += 1
        self.stats["last_at"] = time.time()
        self.stats["last_reason"] = why
        return out

    def status(self) -> dict[str, Any]:
        s = self.stats
        return {"ready": self.ready, "loaded": self._streamer is not None, "model": self.model_dir.name,
                "error": self.error, "answers": s["answers"], "last_at": s["last_at"], "last_reason": s["last_reason"],
                "avg_ms": round(s["ms_total"] / s["answers"]) if s["answers"] else None}


def _trim(turns: list[tuple[str, str]], budget: int) -> list[tuple[str, str]]:
    """The most recent turns that fit in ``budget`` characters, oldest first."""
    kept: list[tuple[str, str]] = []
    used = 0
    for role, text in reversed(turns):
        text = " ".join(str(text).split())[:800]
        if not text:
            continue
        if used + len(text) > budget:
            break
        kept.append((role, text))
        used += len(text)
    return list(reversed(kept))


def history_from(messages: list[dict[str, Any]]) -> list[tuple[str, str]]:
    """The plain-text turns of a Claude conversation (tool calls, results and context left out)."""
    out: list[tuple[str, str]] = []
    for m in messages:
        role = m.get("role")
        if role not in ("user", "assistant"):
            continue
        content = m.get("content")
        if isinstance(content, str):
            text = content
        else:
            text = " ".join(b.get("text", "") for b in content or [] if isinstance(b, dict) and b.get("type") == "text"
                            and not str(b.get("text", "")).startswith("<context>"))
        if text.strip():
            out.append((role, text.strip()))
    return out
