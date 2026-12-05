"""Local quality gate: up to 50 of the user's real questions, answered by the local model and checked against what
Claude actually told him, so switching background work (or chat) to "Local first" is a decision with data.

* The questions are the user's own turns from Basil's history (chat, voice, HUD; never "zz-test", demo or staff
  sessions), each paired with Claude's reply in the same session. Only replies Claude gave without a tool count:
  a question that needed live data (calendar, mail, house) can't be judged without the same tools, so it's
  counted as skipped, not failed.
* Claude is never called: its reference answers are the ones already in the history, so the eval costs nothing.
  Its speed comes from the reply times Basil logs with each answer (when it has them).
* Grading is plain code, no judge model: how much of Claude's answer the local one agrees with (content-word
  F1) and how many of Claude's hard facts it repeats (numbers, times, names). Each answer passes at 0.45.
* The verdict reads "ready" only when at least 80% pass and the median local answer is under 10 seconds.

* It runs by itself every night at 2 AM (the user said yes), only plugged in, with memory to spare and the
  local model answering; otherwise it tries again until 3 AM and leaves the last result as it was.

The result is written to ``<data>/local_eval.json`` and shows on Systems. Questions stay on this PC.
Switching the local model stops a running eval without a result, so one result never mixes two models.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import statistics
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from ..vitals import battery, memory

log =logging.getLogger(__name__)

RESULT_FILE = "local_eval.json"
LIMIT = 50
PASS_AT = 0.45
READY_PASS_RATE = 0.8
READY_MS = 10_000
PER_QUESTION_S = 120.0
MAX_TOKENS = 300
NIGHT_HOUR = 2
NIGHT_KEY = "localeval.night"  # the last date the nightly run started, so a restart never runs it twice
NIGHT_CHECK_S = 600.0
MIN_FREE_GB = 6.0  # with less than this free, loading the model would drag the whole PC (and Basil's voice) down
PERSON = {"chat", "voice", "hud", "user", "cli"}
SYSTEM = ("You are Basil, the user's personal assistant. Answer his message the way a sharp, friendly chief of staff "
          "would: short, plain, warm. Never make up facts about his day; say so when you'd need to look.")
_STOP = set("""a an the and or but if then so to of in on at for with from by as is are was were be been being it
its this that these those i you he she we they me my your our their his her them us do does did done have has had
not no yes just very really can could would should will shall may might must what which who whom whose when where
why how all any some more most other such than too also about into over after before up down out off again here
there once only own same s t don now ok okay get got go going""".split())
_NUM = re.compile(r"\b\d+(?:[.,:]\d+)?\s*(?:am|pm|%)?\b", re.I)
_NAME = re.compile(r"(?<![.!?]\s)(?<!^)\b[A-Z][a-z]{2,}\b")


def _words(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9']+", (text or "").lower()) if w not in _STOP and len(w) > 1]


def facts(text: str) -> set[str]:
    """Claude's hard facts: numbers and times, and capitalized names that don't just start a sentence."""
    out = {re.sub(r"\s+", "", m.group(0).lower()) for m in _NUM.finditer(text or "")}
    out |= {m.group(0).lower() for m in _NAME.finditer(text or "")}
    return out


def score(reference: str, answer: str) -> dict[str, Any]:
    """Agreement of ``answer`` with Claude's ``reference``: content-word F1, fact recall, and the blend."""
    ref, ans = _words(reference), _words(answer)
    if not ref or not ans:
        return {"f1": 0.0, "facts": None, "agreement": 0.0, "passed": False}
    common = 0
    pool = list(ans)
    for w in ref:
        if w in pool:
            pool.remove(w)
            common += 1
    p, r = common / len(ans), common / len(ref)
    f1 = 0.0 if not common else 2 * p * r / (p + r)
    want = facts(reference)
    have = {re.sub(r"\s+", "", x) for x in facts(answer)} | set(ans)
    recall = None if not want else sum(1 for f in want if f in have or f.rstrip("%") in have) / len(want)
    agreement = f1 if recall is None else 0.5 * f1 + 0.5 * recall
    # short replies ("Enjoy the lounge.") share few words by chance: give them a fair floor on F1 alone
    agreement = round(min(1.0, agreement * (1.4 if len(ref) <= 6 else 1.0)), 3)
    return {"f1": round(f1, 3), "facts": None if recall is None else round(recall, 3), "agreement": agreement,
            "passed": agreement >= PASS_AT}


def collect(db: Any, limit: int = LIMIT) -> dict[str, Any]:
    """The user's real questions with Claude's tool-free replies, newest first. {"pairs": [...], "skipped_tools": n}."""
    rows = db.query("SELECT id, ts, session, role, content, meta FROM episodes ORDER BY session, id")
    pairs: list[dict[str, Any]] = []
    skipped = 0
    pending: dict[str, dict[str, Any]] = {}
    for r in rows:
        session = str(r["session"] or "")
        if session.startswith(("zz-test", "demo", "staff", "sim")):
            continue
        try:
            meta = json.loads(r["meta"] or "{}")
        except ValueError:
            meta = {}
        if r["role"] == "user":
            text = str(r["content"] or "").strip()
            ok = meta.get("source") in PERSON and len(_words(text)) >= 2 and not text.startswith(("[", "<"))
            pending[session] = {"q": text, "ts": r["ts"], "id": r["id"]} if ok else {}
        elif r["role"] == "assistant":
            asked = pending.pop(session, None)
            if not asked or meta.get("engine", "claude") != "claude":  # older rows name none
                continue
            if meta.get("tools"):
                skipped += 1
                continue
            reply = str(r["content"] or "").strip()
            if len(_words(reply)) < 2:
                continue
            pairs.append({**asked, "ref": reply, "ref_ms": meta.get("ms")})
    pairs.sort(key=lambda p: p["ts"], reverse=True)
    return {"pairs": pairs[:limit], "skipped_tools": skipped, "available": len(pairs)}


async def run(local: Any, db: Any, data_dir: Path, *, limit: int = LIMIT, system: str = SYSTEM,
              clock: Callable[[], float] = time.perf_counter, per_question_s: float = PER_QUESTION_S,
              now: Callable[[], datetime] = datetime.now) -> dict[str, Any]:
    """Ask the local model each question, grade it against Claude's reply, write and return the result."""
    pinned = getattr(local, "model", None)  # before the first await: the label and every answer are this model
    switches = getattr(local, "_switches", 0)  # the name alone can't show a switch away and back

    def switched() -> bool:
        return getattr(local, "model", None) != pinned or getattr(local, "_switches", 0) != switches

    model = str(pinned or getattr(local, "name", "") or "local model")
    result: dict[str, Any] = {"ran": False, "model": model, "at": now().isoformat(timespec="minutes"),
                              "pass_at": PASS_AT, "items": []}
    if local is None:
        result["reason"] = "no local model is set up"
        return result
    try:
        up = await local.ready()
    except Exception:  # noqa: BLE001
        up = False
    if switched():
        return _switched(result)
    if not up:
        result["reason"] = "the local model server isn't answering"
        write(data_dir, result)
        return result
    found = collect(db, limit)
    result["skipped_tools"] = found["skipped_tools"]
    if not found["pairs"]:
        result["reason"] = "no tool-free questions in the history yet"
        write(data_dir, result)
        return result
    items = []
    for p in found["pairs"]:
        if switched():
            return _switched(result)
        start = clock()
        error = ""
        try:
            answer = await asyncio.wait_for(local.complete(system, p["q"], MAX_TOKENS), per_question_s)
        except asyncio.TimeoutError:
            answer, error = "", f"no answer in {int(per_question_s)} s"
        except Exception as exc:  # noqa: BLE001 - one bad question doesn't end the eval
            answer, error = "", type(exc).__name__
        ms = round((clock() - start) * 1000)
        graded = score(p["ref"], answer)
        items.append({"q": p["q"][:160], "ref": p["ref"][:240], "answer": answer[:240], "ms": ms,
                      "ref_ms": p.get("ref_ms"), **graded, **({"error": error} if error else {})})
    if switched():  # during the last answer
        return _switched(result)
    result.update(summarize(items))
    result["items"] = items
    result["ran"] = True
    write(data_dir, result)
    return result


def _switched(result: dict[str, Any]) -> dict[str, Any]:
    """One model per result: the run stops here and the last result on disk stays as it was."""
    result["reason"] = "stopped: the local model was switched during the run"
    log.info("local eval %s", result["reason"])
    return result


def summarize(items: list[dict[str, Any]]) -> dict[str, Any]:
    n = len(items)
    passed = sum(1 for i in items if i.get("passed"))
    local_ms = [i["ms"] for i in items if not i.get("error")]
    ref_ms = [int(i["ref_ms"]) for i in items if isinstance(i.get("ref_ms"), (int, float))]
    rate = passed / n if n else 0.0
    med = int(statistics.median(local_ms)) if local_ms else None
    out: dict[str, Any] = {"n": n, "passed": passed, "pass_rate": round(rate, 3),
                           "agreement": round(sum(i["agreement"] for i in items) / n, 3) if n else 0.0,
                           "local_ms": med, "claude_ms": int(statistics.median(ref_ms)) if ref_ms else None,
                           "errors": sum(1 for i in items if i.get("error"))}
    why = []
    if rate < READY_PASS_RATE:
        why.append(f"{passed} of {n} pass (needs {int(READY_PASS_RATE * 100)}%)")
    if med is None or med > READY_MS:
        why.append("too slow" if med is None else f"median {med / 1000:.1f} s (needs under {READY_MS // 1000} s)")
    out["ready"] = not why
    out["verdict"] = "ready for Local first" if not why else "not yet: " + "; ".join(why)
    return out


def write(data_dir: Path, result: dict[str, Any]) -> Path:
    path = Path(data_dir) / RESULT_FILE
    path.write_text(json.dumps(result, indent=2), encoding="utf-8")
    return path


def load(data_dir: Path) -> dict[str, Any] | None:
    try:
        return json.loads((Path(data_dir) / RESULT_FILE).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def systems_line(data_dir: Path) -> dict[str, Any] | None:
    """The Systems row for the last eval, or None when it has never run."""
    r = load(data_dir)
    if r is None:
        return None
    when = str(r.get("at") or "")[:16].replace("T", " ")
    if not r.get("ran"):
        return {"name": "Local quality gate", "ok": False, "detail": f"{r.get('model')} · {when}",
                "error": str(r.get("reason") or "didn't run")}
    speed = f"{r['local_ms'] / 1000:.1f} s" if r.get("local_ms") is not None else "?"
    vs = f" vs Claude {r['claude_ms'] / 1000:.1f} s" if r.get("claude_ms") is not None else ""
    detail = (f"{r['model']} · {r['passed']}/{r['n']} agree with Claude · median {speed}{vs} · {when}")
    line = {"name": "Local quality gate", "ok": bool(r.get("ready")), "detail": detail}
    if not r.get("ready"):
        line["error"] = str(r.get("verdict"))
    return line


class LocalEval:
    """Holds the one eval that may run at a time (a run on a laptop CPU can take most of an hour)."""

    def __init__(self, db: Any, data_dir: Path, local_fn: Callable[[], Any], *,
                 now_fn: Callable[[], datetime] = datetime.now, battery_fn: Callable[[], Any] = battery,
                 memory_fn: Callable[[], Any] = memory) -> None:
        self.db, self.data_dir, self.local_fn = db, Path(data_dir), local_fn
        self.now_fn, self.battery_fn, self.memory_fn = now_fn, battery_fn, memory_fn
        self.task: asyncio.Task | None = None
        self._loop: asyncio.Task | None = None

    async def nightly(self) -> str:
        """Start tonight's run if it's due and the PC can take it. Returns "started" or why not."""
        now = self.now_fn()
        today = now.date().isoformat()
        if now.hour != NIGHT_HOUR:
            return "not 2 AM"
        if self.db.get_setting(NIGHT_KEY, "") == today:
            return "already ran tonight"
        if self.running:
            return "already running"
        power = self.battery_fn()
        if power and not power.get("plugged"):
            return "on battery"
        mem = self.memory_fn()
        if mem and mem["total_gb"] - mem["used_gb"] < MIN_FREE_GB:
            return "not enough free memory"
        local = self.local_fn()
        try:
            up = local is not None and await local.ready()
        except Exception:  # noqa: BLE001
            up = False
        if not up:
            return "the local model isn't answering"
        self.db.set_setting(NIGHT_KEY, today)
        self.start()
        return "started"

    def start_loop(self) -> None:
        async def loop() -> None:
            while True:
                await asyncio.sleep(NIGHT_CHECK_S)
                try:
                    why = await self.nightly()
                    if why not in ("not 2 AM", "already ran tonight"):
                        log.info("nightly local eval: %s", why)
                except Exception:  # noqa: BLE001 - tomorrow night tries again
                    log.exception("nightly local eval failed")

        self._loop = asyncio.get_running_loop().create_task(loop(), name="localeval-nightly")

    async def stop(self) -> None:
        tasks = [t for t in (self._loop, self.task) if t is not None and not t.done()]
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    @property
    def running(self) -> bool:
        return self.task is not None and not self.task.done()

    def last(self) -> dict[str, Any] | None:
        return load(self.data_dir)

    def start(self, limit: int = LIMIT) -> bool:
        """Start a run in the background; False when one is already running."""
        if self.running:
            return False
        self.task = asyncio.ensure_future(run(self.local_fn(), self.db, self.data_dir, limit=limit))
        return True


def register_localeval_tools(registry: Any, ev: LocalEval) -> None:
    from ..security import PERSON_SOURCES
    from ..skills.registry import Tool, obj_schema

    async def gate(a: dict[str, Any], c: Any) -> Any:
        if a.get("run"):
            if getattr(c, "source", "") not in PERSON_SOURCES:
                return {"error": "only the user starts the local eval"}
            return {"started": ev.start(), "running": True,
                    "note": "It runs in the background; on this laptop it can take most of an hour."}
        last = ev.last()
        return {"running": ev.running, "last": {k: v for k, v in (last or {}).items() if k != "items"} or None}

    registry.register(Tool(
        "local_quality_gate",
        "The local model graded on the user's real questions against Claude's actual replies: how many agree, median "
        "speed, and whether it's ready for Local first. Set run=true to start a new eval (free, slow).",
        obj_schema({"run": {"type": "boolean"}}), gate, category="system", skill_callable=False))
