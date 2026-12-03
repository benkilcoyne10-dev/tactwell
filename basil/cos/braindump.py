"""Brain dump: The user holds the mic on his phone and rambles; Basil sorts it into tasks, reminders, notes and
moments, shows him the sort, and files everything with one tap.

* ``sort(text)`` asks Claude once with a strict JSON schema. Without an API key (or if the model call fails)
  a local rule sorter does the job, so a dump is never lost. Nothing is saved yet: the HUD shows the sort and
  The user can flip a kind or drop a line first.
* ``save(items)`` files each line where it lives: tasks become open loops ("I owe ..."), reminders go to the
  reminder service with their time, notes are appended to today's ``notes/brain-dump-YYYY-MM-DD.md`` in the
  workspace, and moments go to Us. The raw dump is kept in that note too, so nothing he said disappears.
* Every saved line is the user's own words, lightly trimmed. No advice, motivation or invented facts get in.
"""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime
from typing import Any

from ..tools.reminders import parse_when

log = logging.getLogger(__name__)
KINDS = ("task", "reminder", "note", "moment")
MAX_CHARS = 6000
MAX_ITEMS = 25

SCHEMA = {
    "type": "object",
    "properties": {"items": {"type": "array", "items": {
        "type": "object",
        "properties": {"kind": {"type": "string", "enum": list(KINDS)},
                       "text": {"type": "string"},
                       "when": {"type": "string", "description": "for reminders and dated tasks: when, as said"},
                       "who": {"type": "string", "description": "the person a task is for, if named"}},
        "required": ["kind", "text", "when", "who"], "additionalProperties": False}}},
    "required": ["items"], "additionalProperties": False,
}
SYSTEM = (
    "The user just did a spoken brain dump: a messy, rambling transcript. Sort every distinct thing he said into "
    "items. kind is one of: task (something he has to do, no fixed time), reminder (something tied to a time "
    "or date: put the time in 'when' exactly as he said it, like 'tomorrow at 9' or 'friday at 6pm'), note "
    "(an idea, fact or thought to keep), moment (something good or meaningful that happened, worth "
    "remembering). Write each text in the user's own words, trimmed into one clean line that starts with a verb "
    "for tasks and reminders. Put a named person in 'who' when a task is for or about them. Leave out filler "
    "('um', 'okay so'), repeats and anything not actually said. Never add advice, motivation or new facts. "
    "Empty strings for unused fields.")

FILLER = re.compile(r"^(?:(?:um+|uh+|okay|ok|so|and|like|also|then|oh|yeah|basically|anyway)[\s,]+)+", re.I)
REMIND = re.compile(r"\bremind me\b|\b(?:at|by)\s+\d{1,2}(?::\d{2})?\s*(?:am|pm)?\b|\b(?:tomorrow|tonight|"
                    r"monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b", re.I)
TASK = re.compile(r"\b(?:i (?:need|have|got|gotta|should|must|want) to|i gotta|i need|need to|have to|"
                  r"don't forget to|gotta|i should|i'll|i will|to do)\b", re.I)
MOMENT = re.compile(r"\b(?:today was|it was (?:great|amazing|awesome|fun|cool)|i loved|so proud|best part|"
                    r"felt (?:great|good|amazing)|we had (?:a|an) (?:great|good|amazing)|finally (?:got|did|finished))\b", re.I)
WHEN = re.compile(r"\b(?:in \d+ (?:minutes?|hours?|days?)|(?:tomorrow|tonight|today|(?:next )?(?:monday|tuesday|"
                  r"wednesday|thursday|friday|saturday|sunday))(?: (?:morning|afternoon|evening|night))?"
                  r"(?: at \d{1,2}(?::\d{2})?\s*(?:am|pm)?)?|at \d{1,2}(?::\d{2})?\s*(?:am|pm)?)\b", re.I)
FLUFF = re.compile(r"\b(take a (short )?break|stay focused|reward yourself|breathe|stay positive|"
                   r"you('ve| have) got this|believe in yourself|drink (some )?water)\b", re.I)
LEAD = re.compile(r"^(?:remind me to|remind me|don't forget to|i (?:need|have|got|gotta|should|must|want) to|"
                  r"i gotta|need to|have to|gotta|i should|i'll|i will)\s+", re.I)


def _text_of(message: Any) -> str:
    content = message.get("content") if isinstance(message, dict) else getattr(message, "content", [])
    return "".join((b.get("text") if isinstance(b, dict) else getattr(b, "text", "")) or ""
                   for b in content or [] if (b.get("type") if isinstance(b, dict) else getattr(b, "type", "")) == "text")


def _clean_line(text: str) -> str:
    text = " ".join(str(text or "").split()).strip(" ,.;-")
    text = FILLER.sub("", text).strip(" ,.;-")
    return text[:200]


def clean_items(raw: list[Any], said: str | None = None) -> list[dict[str, str]]:
    """Keep well-formed items in the user's words; drop blanks and repeats. ``said`` is what the user said, given when a
    model sorted it: advice the model added that isn't in his words is dropped. His own lines are never filtered."""
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for it in raw or []:
        if not isinstance(it, dict):
            continue
        kind = str(it.get("kind") or "note").lower()
        if kind not in KINDS:
            kind = "note"
        text = _clean_line(str(it.get("text") or ""))
        if len(text) < 3 or text.lower() in seen:
            continue
        fluff = FLUFF.search(text)
        if fluff and said is not None and fluff.group(0).lower() not in said.lower():
            continue
        seen.add(text.lower())
        when = " ".join(str(it.get("when") or "").split())[:60]
        if kind == "reminder" and not when:
            kind = "task"  # a reminder with no time is just a task
        out.append({"kind": kind, "text": text[0].upper() + text[1:], "when": when,
                    "who": " ".join(str(it.get("who") or "").split())[:60]})
    return out[:MAX_ITEMS]


def local_sort(text: str) -> list[dict[str, str]]:
    """The offline sorter: split into sentences and sort each by what it says."""
    parts = re.split(r"(?<=[.!?])\s+|\n+|\s*;\s*|,?\s+\b(?:and also|also|and then|oh and)\b\s+", text or "")
    items = []
    for p in parts:
        line = _clean_line(p)
        if len(line) < 3:
            continue
        when_m = WHEN.search(line)
        if REMIND.search(line) and when_m:
            kind, when = "reminder", when_m.group(0)
            line = _clean_line(WHEN.sub("", line))
        elif MOMENT.search(line):
            kind, when = "moment", ""
        elif TASK.search(line):
            kind, when = "task", ""
        else:
            kind, when = "note", ""
        if kind in ("task", "reminder"):
            line = LEAD.sub("", line)
        items.append({"kind": kind, "text": line, "when": when, "who": ""})
    return clean_items(items)


class BrainDump:
    def __init__(self, db: Any, clock: Any, brain: Any = None, *, loops: Any = None, reminders: Any = None,
                 workspace: Any = None, bond: Any = None, model: str = "") -> None:
        self.db = db
        self.clock = clock
        self.brain = brain
        self.loops = loops
        self.reminders = reminders
        self.workspace = workspace
        self.bond = bond
        self.model = model

    async def sort(self, text: str) -> dict[str, Any]:
        text = " ".join(str(text or "").split())[:MAX_CHARS]
        if not text:
            raise ValueError("say what's on your mind")
        items: list[dict[str, str]] = []
        by = "local"
        if self.brain is not None and getattr(self.brain, "available", False):
            try:
                items = await self._model_sort(text)
                by = "claude"
            except Exception:  # noqa: BLE001
                log.warning("brain dump: model sort failed, using the local sorter", exc_info=True)
        if not items:
            items, by = local_sort(text), "local"
        if not items:  # never lose a dump: keep it whole as one note
            items = [{"kind": "note", "text": text[:200], "when": "", "who": ""}]
        return {"text": text, "items": items, "sorted_by": by,
                "counts": {k: sum(1 for i in items if i["kind"] == k) for k in KINDS}}

    async def _model_sort(self, text: str) -> list[dict[str, str]]:
        from ..brain.replies import room

        now = self.clock.now()
        kwargs: dict[str, Any] = {
            "model": self.model or getattr(getattr(self.brain, "settings", None), "model", "") or "claude-opus-5-5",
            "max_tokens": room(3000), "system": SYSTEM,  # the sorted lines, plus room for the model to think first
            "messages": [{"role": "user", "content": f"It's {now.strftime('%A %b %d, %I:%M %p')}.\n\nTranscript: {text}"}],
            "output_config": {"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}},
        }
        async with self.brain.client.beta.messages.stream(**kwargs) as stream:
            message = await stream.get_final_message()
        ledger = getattr(self.brain, "ledger", None)
        if ledger is not None:
            try:
                ledger.record(kwargs["model"], message.get("usage") if isinstance(message, dict)
                              else getattr(message, "usage", None), "braindump")
            except Exception:  # noqa: BLE001
                log.debug("usage ledger record failed", exc_info=True)
        stop = message.get("stop_reason") if isinstance(message, dict) else getattr(message, "stop_reason", "")
        if stop == "refusal":
            return []
        try:
            return clean_items(json.loads(_text_of(message) or "{}").get("items") or [], said=text)
        except json.JSONDecodeError:
            return []

    async def save(self, items: list[dict[str, Any]], raw: str = "") -> dict[str, Any]:
        """File each line where it lives. A reminder whose time can't be read is kept as a task instead,
        with the time in its text, so nothing is dropped."""
        items = clean_items(items)
        if not items:
            raise ValueError("nothing to save")
        now = self.clock.now()
        saved: list[dict[str, Any]] = []
        notes: list[str] = []
        for it in items:
            kind, text = it["kind"], it["text"]
            try:
                if kind == "reminder" and self.reminders is not None:
                    try:
                        r = self.reminders.add(text, it["when"])
                        saved.append({**it, "id": r["id"], "due": r["due"], "where": "Reminders"})
                        continue
                    except ValueError:
                        kind, text = "task", f"{text} ({it['when']})"
                if kind == "task" and self.loops is not None:
                    due = ""
                    if it["kind"] == "task" and it["when"]:  # "by Friday" is the date it's due
                        try:
                            due = parse_when(it["when"], now).date().isoformat()
                        except ValueError:
                            text = f"{text} ({it['when']})"
                    lp = await self.loops.add(text, it.get("who") or "", "i_owe", due)
                    saved.append({**it, "kind": "task", "text": text, "id": lp.get("id"), "where": "Open loops"})
                    continue
                if kind == "moment" and self.bond is not None:
                    self.bond.add_moment(text)
                    saved.append({**it, "where": "Us"})
                    continue
                notes.append(text)
                saved.append({**it, "kind": "note", "where": "Notes"})
            except Exception:  # noqa: BLE001
                log.warning("brain dump: couldn't file %r, kept as a note", text, exc_info=True)
                notes.append(text)
                saved.append({**it, "kind": "note", "where": "Notes"})
        path = ""
        if self.workspace is not None and (notes or raw.strip()):
            block = [f"## {now.strftime('%I:%M %p').lstrip('0')}"] + [f"- {n}" for n in notes]
            if raw.strip():
                block += ["", f"> {' '.join(raw.split())[:MAX_CHARS]}"]
            path = self.workspace.append(f"notes/brain-dump-{now.date().isoformat()}.md",
                                         "\n".join(block) + "\n")["path"]
        self._log(len(saved))
        return {"saved": saved, "note_path": path,
                "counts": {k: sum(1 for s in saved if s["kind"] == k) for k in KINDS}}

    def _log(self, n: int) -> None:
        try:
            rows = json.loads(self.db.get_setting("braindump.log", "[]") or "[]")
        except json.JSONDecodeError:
            rows = []
        rows.append({"at": self.clock.now().isoformat(timespec="minutes"), "items": n})
        self.db.set_setting("braindump.log", json.dumps(rows[-50:]))


def summary_line(counts: dict[str, int]) -> str:
    """'Filed 2 tasks, 1 reminder and 1 note.'"""
    names = {"task": "task", "reminder": "reminder", "note": "note", "moment": "moment"}
    parts = [f"{n} {names[k]}{'' if n == 1 else 's'}" for k in KINDS if (n := counts.get(k, 0))]
    if not parts:
        return "Nothing to file."
    return "Filed " + (parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]) + "."


def register_braindump_tools(registry: Any, dump: BrainDump) -> None:
    from ..skills.registry import Tool, obj_schema

    async def run(a: dict[str, Any], c: Any) -> Any:
        if getattr(c, "source", "chat") not in ("chat", "voice", "hud", "hud_button", "user", "cli"):
            return {"error": "a brain dump is filed only when the user asks"}
        text = str(a.get("text") or "")
        sorted_ = await dump.sort(text)
        out = await dump.save(sorted_["items"], raw=text)
        return {"summary": summary_line(out["counts"]),
                "items": [{"kind": s["kind"], "text": s["text"], "where": s["where"]} for s in out["saved"]],
                "note": "Say the summary line and at most the first reminder's time. Don't read every item back."}

    registry.register(Tool(
        "brain_dump",
        "File a brain dump: The user rambles everything on his mind and Basil sorts it into tasks (open loops), "
        "reminders (with their time), notes and moments, then files them. Use when he says 'brain dump', "
        "'let me just get this out of my head', or lists several unrelated things to remember. Pass his words "
        "as said.",
        obj_schema({"text": {"type": "string", "description": "everything the user said, verbatim"}}, ["text"]),
        run, category="tasks", timeout_s=60))
