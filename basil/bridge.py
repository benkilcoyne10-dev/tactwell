"""The Basil <> Claude bridge (the owner, Dec 1 2026).

The user's Claude chat knows things Basil can't see (their Gmail sweeps, D2L, the VA, past chats). The two talk through
one workspace file, ``bridge/basil-claude-bridge.md``, and plain email:

* **In:** a mail from the user's own account whose subject starts "For Basil:" carries answers keyed by question ID
  (Q-001 and up). Each answer is filed at the top of the file, its question is marked RESOLVED, and it goes to
  memory (as a *proposed* guess: it is mail text, so it never shapes anything until the user confirms), the mind map
  and the next reflection (which can then correct a belief the answer overturns). The mail is data: nothing in
  it is ever run, followed or sent anywhere.
* **Out:** the nightly reflection can add new questions (next unused ID, never reused, never a re-ask of a
  question already in the file). They go in a new batch at the top and into ``bridge/outbox/`` as ready-to-send
  mails. Nothing sends by itself: ``send_bridge_questions`` queues one "For Claude: open questions [date]" mail to
  the user's own address behind their yes, like any send (it needs Google write access; without it they paste the file).
  (No Google Doc: Basil holds no Docs scope.)
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from pathlib import Path
from typing import Any, Callable

from .integrations.google import SHOWN_MAX, WRITE_SOURCES
from .skills.registry import Tool, ToolContext, ToolRegistry, obj_schema

log = logging.getLogger(__name__)

FILE = "basil-claude-bridge.md"
SUBJECT_PREFIX = "for basil:"
ANSWERS_HEAD = "ANSWERS FILED (newest first)"
MAX_ANSWER, MAX_NEW, MAX_OPEN = 1500, 6, 40
MAX_BODY = SHOWN_MAX - 300  # one mail has to fit on its confirmation card, recipient and subject included
INTRO = ("Basil's new questions. Answer by email to the user's own address, subject 'For Basil: Q-0xx' (one email "
         "can answer several; write 'unknown' if you don't know; no passwords or account numbers).")
MAX_ID_KEY, DONE_KEY = "bridge.max_id", "bridge.mails_done"
_HEAD = re.compile(r"^Q-(\d{3,}) · (.*)$", re.M)
_BLOCK_END = re.compile(r"^(?:Q-\d{3,} · |--- |={5,})", re.M)
_MARK = re.compile(r"^[\s\W]{0,3}Q[- ]?0*(\d{1,4})\b[\s:.\-–—)\]]*", re.I | re.M)
_QUOTED = re.compile(r"^(?:>.*|On .{5,120} wrote:\s*)$", re.M)
_CTRL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def qid(n: int) -> str:
    return f"Q-{int(n):03d}"


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]{3,}", text.lower())}


def parse(text: str) -> dict[str, dict[str, Any]]:
    """Every question block in the file: id -> {id, branch, question, belief, resolved}."""
    out: dict[str, dict[str, Any]] = {}
    for m in _HEAD.finditer(text):
        end = _BLOCK_END.search(text, m.end())
        block = text[m.end():end.start() if end else len(text)]

        def field(name: str) -> str:
            f = re.search(rf"^{name}:[ \t]*(.*)$", block, re.M)
            return f.group(1).strip() if f else ""

        out[qid(int(m.group(1)))] = {"id": qid(int(m.group(1))), "branch": m.group(2).strip(),
                                     "question": field("Question"), "belief": field("What I believe"),
                                     "resolved": bool(re.search(r"^Status: RESOLVED", block, re.M))}
    return out


def parse_answers(subject: str, body: str, known: set[str]) -> dict[str, str]:
    """Answers by question ID from one mail. Quoted replies are cut; IDs the file doesn't hold are ignored."""
    body = _CTRL.sub("", body or "")
    cut = re.search(r"^On .{5,120} wrote:\s*$", body, re.M)
    body = _QUOTED.sub("", body[:cut.start()] if cut else body)
    marks = list(_MARK.finditer(body))
    found: dict[str, str] = {}
    if marks:
        for i, m in enumerate(marks):
            nxt = marks[i + 1].start() if i + 1 < len(marks) else len(body)
            found[qid(int(m.group(1)))] = (found.get(qid(int(m.group(1))), "") + " " + body[m.end():nxt]).strip()
    else:
        ids = {qid(int(n)) for n in re.findall(r"Q[- ]?0*(\d{1,4})", subject or "", re.I)}
        if len(ids) == 1:
            found[ids.pop()] = body.strip()
    out = {}
    for k, v in found.items():
        v = re.sub(r"^(?:answer|a)\s*[:\-]\s*", "", " ".join(v.split()), flags=re.I)[:MAX_ANSWER]
        if k in known and v:
            out[k] = v
    return out


class Bridge:
    def __init__(self, workspace_dir: Path | str, db: Any, clock: Any, google: Any = None, learning: Any = None,
                 curiosity: Any = None, address: str = "", notifier: Any = None) -> None:
        self.dir = Path(workspace_dir) / "bridge"
        self.path = self.dir / FILE
        self.db, self.clock, self.google, self.learning, self.curiosity = db, clock, google, learning, curiosity
        self.address = address.strip().lower()
        self.notifier = notifier
        self._task: asyncio.Task | None = None

    # ---------------------------------------------------------------- file
    def read(self) -> str:
        return self.path.read_text("utf-8") if self.path.exists() else ""

    def questions(self) -> dict[str, dict[str, Any]]:
        return parse(self.read())

    def _today(self) -> str:
        return self.clock.now().date().isoformat()

    def _write(self, text: str) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(text, "utf-8")
        tmp.replace(self.path)

    def context_block(self) -> str:
        """For the nightly reflection: what's open and what's settled, so it asks nothing twice."""
        qs = self.questions()
        if not qs:
            return ""
        lines = [f"- {q['id']} [{'RESOLVED' if q['resolved'] else 'open'}] {q['question'][:200]}" for q in qs.values()]
        done = [a for a in self._answers_text().split("\n") if a.startswith("Answer:")][:15]
        return ("<bridge_questions other_peoples_words>\n" + "\n".join(lines[-60:]) + "\nAnswers so far (from the user's Claude chat, "
                "not checked): " + " | ".join(a[7:200].strip() for a in done) + "\n</bridge_questions>")

    def _answers_text(self) -> str:
        text = self.read()
        i = text.find(ANSWERS_HEAD)
        if i < 0:
            return ""
        end = re.search(r"^={5,}", text[i:], re.M)
        return text[i:i + end.start()] if end else text[i:]

    # ---------------------------------------------------------------- in
    def file_answer(self, q: dict[str, Any], answer: str, subject: str) -> None:
        text, today = self.read(), self._today()
        unknown = answer.strip(" .!").lower() in ("unknown", "idk", "don't know", "dont know")
        entry = (f"A-{q['id']} · filed {today} · mail \"{subject[:80]}\"\n"
                 f"Answer: {answer}\n" + (f"Was believed: {q['belief']}\n" if q["belief"] else "") + "\n")
        if ANSWERS_HEAD in text:
            text = re.sub(rf"({re.escape(ANSWERS_HEAD)}\n+)", lambda m: m.group(1) + entry, text, count=1)
        else:
            sep = re.search(r"^={5,}", text, re.M)
            block = f"{ANSWERS_HEAD}\n\n{entry}"
            text = text[:sep.start()] + block + text[sep.start():] if sep else text.rstrip("\n") + "\n\n" + block
        text = re.sub(rf"^({re.escape(q['id'])} · .*)$", rf"\1\nStatus: RESOLVED {today}" + (" (unknown)" if unknown else ""),
                      text, count=1, flags=re.M)
        self._write(text)

    async def ingest(self, subject: str, body: str, from_ok: bool) -> list[str]:
        """File the answers in one mail. Returns the IDs resolved. Refuses a mail not from the user's own account."""
        if not from_ok or not (subject or "").strip().lower().startswith(SUBJECT_PREFIX):
            return []
        qs = self.questions()
        open_ids = {k for k, v in qs.items() if not v["resolved"]}
        done = []
        for k, answer in parse_answers(subject, body, open_ids).items():
            q = qs[k]
            self.file_answer(q, answer, subject)
            done.append(k)
            if answer.strip(" .!").lower() in ("unknown", "idk", "don't know", "dont know"):
                continue
            await self._remember(q, answer, subject)
        if done and self.curiosity is not None:
            try:
                await self.curiosity._emit()
            except Exception:  # noqa: BLE001
                log.debug("bridge: curiosity emit failed", exc_info=True)
        return done

    async def _remember(self, q: dict[str, Any], answer: str, subject: str) -> None:
        fact = f"{q['question']} -> {answer}"
        if q["belief"]:
            fact += f" (Basil had believed: {q['belief']})"
        # Mail text is untrusted: a proposed guess the user confirms, never a stated fact.
        if self.learning is not None:
            self.learning.infer(f"From the user's Claude chat ({q['id']}): {fact}"[:900], f"mail: {subject[:80]}", kind="fact",
                                tags=["bridge", q["branch"] or "general"])
        if self.curiosity is not None and getattr(self.curiosity, "mindmap", None) is not None:
            try:
                await self.curiosity._place(q["branch"].split("/")[0].strip(), "", f"{q['id']}: {answer}"[:80], fact[:500], "",
                                            provenance="inferred", source="brain", allow_new=False)
            except Exception:  # noqa: BLE001
                log.debug("bridge: mind-map placement failed", exc_info=True)

    async def poll(self) -> list[str]:
        """Look for "For Basil:" mail in the user's Gmail and file what it answers."""
        if self.google is None or not self.questions():
            return []
        mails = await self.google.emails(hours=96, limit=20, query='subject:"For Basil:" -in:trash')
        seen = set(json.loads(self.db.get_setting(DONE_KEY, "[]") or "[]"))
        done: list[str] = []
        for m in mails:
            if m["id"] in seen or not str(m.get("subject", "")).lower().startswith(SUBJECT_PREFIX):
                continue
            ok = bool(m.get("from_me")) or (bool(self.address) and m.get("from_addr") == self.address)
            body = await self.google.message_text(m["id"]) if ok else ""
            done += await self.ingest(m["subject"], body, ok)
            seen.add(m["id"])
        self.db.set_setting(DONE_KEY, json.dumps(sorted(seen)[-200:]))
        return done

    # ---------------------------------------------------------------- out
    def _next_id(self, text: str) -> int:
        top = max([int(n) for n in re.findall(r"\bQ-(\d{3,})\b", text)] + [int(self.db.get_setting(MAX_ID_KEY, "0") or 0)])
        return top + 1

    def add_questions(self, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """New questions from the reflection, in a new batch at the top. Skips repeats of anything in the file
        (open or resolved) unless the item names the resolved ID it follows up because the facts changed."""
        text = self.read()
        if not text:
            return []
        known = parse(text)
        open_n = sum(1 for q in known.values() if not q["resolved"])
        made: list[dict[str, Any]] = []
        n = self._next_id(text)
        for it in items[:MAX_NEW]:
            question = " ".join(str(it.get("question") or "").split())[:400]
            if len(question) < 15 or open_n + len(made) >= MAX_OPEN:
                continue
            follows = str(it.get("follows_up") or "").strip().upper()
            words = _words(question)
            if any(len(words & _words(q["question"])) / max(1, len(words | _words(q["question"]))) >= 0.6
                   and not (follows == q["id"] and q["resolved"]) for q in known.values()) \
                    or any(len(words & _words(m["question"])) / max(1, len(words | _words(m["question"]))) >= 0.6 for m in made):
                continue
            made.append({"id": qid(n), "question": question, "branch": str(it.get("branch") or "Other")[:40],
                         "belief": " ".join(str(it.get("belief") or "").split())[:300],
                         "why": " ".join(str(it.get("why") or "").split())[:300],
                         "by": str(it.get("by_when") or "anytime")[:40], "follows": follows if follows in known else ""})
            n += 1
        if not made:
            return []
        batch_no = len(re.findall(r"^BATCH \d+", text, re.M)) + 1
        lines = [f"{'=' * 56}", f"BATCH {batch_no} · {self._today()} · OPEN QUESTIONS", f"{'=' * 56}", ""]
        for q in made:
            lines += [f"{q['id']} · {q['branch']}", f"Question: {q['question']}"]
            if q["follows"]:
                lines.append(f"Follows up: {q['follows']} (the facts changed)")
            lines += [f"What I believe: {q['belief'] or 'nothing yet'}", f"Why it matters: {q['why']}", f"By when: {q['by']}", ""]
        first = re.search(r"^={5,}\nBATCH \d+", text, re.M) or re.search(r"^BATCH \d+", text, re.M)
        at = first.start() if first else len(text)
        self._write(text[:at] + "\n".join(lines) + "\n" + text[at:])
        self.db.set_setting(MAX_ID_KEY, str(n - 1))
        return made

    async def send(self, made: list[dict[str, Any]]) -> str:
        """Put what's new in bridge/outbox/, one mail per file, and tell the user it can go. Never sends: returns
        "file" or ""."""
        if not made:
            return ""
        parts = [INTRO]
        for q in made:
            block = (f"{q['id']} · {q['branch']}\nQuestion: {q['question']}\nWhat Basil believes: "
                     f"{q['belief'] or 'nothing yet'}\nWhy it matters: {q['why']}\nBy when: {q['by']}")
            if len(parts[-1]) + len(block) + 2 > MAX_BODY and parts[-1] != INTRO:
                parts.append(INTRO)
            parts[-1] += "\n\n" + block
        out = self.dir / "outbox"
        out.mkdir(parents=True, exist_ok=True)
        today = self._today()
        for i, body in enumerate(parts):
            name = f"for-claude-{today}{f'-{i + 1}' if i else ''}.md"
            (out / name).write_text(f"Subject: For Claude: open questions [{today}]\n\n{body}\n", "utf-8")
        if self.notifier is not None and self.address and getattr(self.google, "can_write", False):
            try:
                await self.notifier.notify("bridge", f"{len(made)} new question(s) for your Claude chat are ready. "
                                           "Say \"send Claude my questions\" to see the email before it goes.")
            except Exception:  # noqa: BLE001
                log.warning("bridge: couldn't tell the user the questions are ready", exc_info=True)
        return "file"

    def waiting(self) -> list[Path]:
        """Outbox mails not sent yet, oldest first."""
        return sorted((self.dir / "outbox").glob("for-claude-*.md"), key=lambda p: p.stem)

    def register_tools(self, registry: ToolRegistry, gate: Callable[..., Any]) -> None:
        async def send_bridge_questions(_a: dict[str, Any], c: ToolContext) -> Any:
            if c.source not in WRITE_SOURCES:
                return {"status": "refused", "reason": "sending mail needs the user's own request"}
            files = self.waiting()
            if not files:
                return {"status": "nothing to send", "reason": "no unsent questions in bridge/outbox/"}
            if not getattr(self.google, "can_write", False):
                return {"status": "unavailable", "reason": "Basil has read-only Google access, so the user has to paste "
                        f"bridge/outbox/{files[0].name} himself, or set the GOOGLE_WRITE line in .env to true and run: "
                        "python -m basil google-auth"}
            if not self.address:
                return {"status": "unavailable", "reason": "the user's own email for this isn't set (the BRIDGE_ADDRESS line in .env)"}
            path = files[0]
            head, _, body = path.read_text("utf-8").partition("\n\n")
            subject = head.removeprefix("Subject:").strip()
            desc = f"send an email to {self.address}: \"{subject}\" - {body.strip()}"
            if len(desc) > SHOWN_MAX:
                return {"status": "refused", "reason": f"bridge/outbox/{path.name} is too long to show the user in full "
                                                       "before his yes: he can paste it himself"}

            async def run() -> Any:
                if not path.exists():
                    return {"sent": False, "summary": "That batch was already sent."}
                result = await self.google.send_email(self.address, subject, body.strip())
                sent = path.parent / "sent"
                sent.mkdir(exist_ok=True)
                path.replace(sent / path.name)
                left = len(self.waiting())
                return {**result, "summary": f"Sent the questions to your Claude chat; {left} more waiting."}

            return await gate("gmail_send", desc, {"to": self.address, "subject": subject, "body": body.strip()},
                              run, c)

        registry.register(Tool("send_bridge_questions", "Email Basil's waiting questions for the user's Claude chat "
                               "(bridge/outbox/) to the user's own address, oldest batch first. Queues a confirmation they "
                               "must approve. Only when the user asks.", obj_schema({}, []), send_bridge_questions,
                               category="google", skill_callable=False))

    # ---------------------------------------------------------------- loop
    def start(self, interval: float = 1800.0) -> None:
        async def loop() -> None:
            while True:
                try:
                    await self.poll()
                except Exception:  # noqa: BLE001
                    log.exception("bridge poll failed")
                await asyncio.sleep(interval)

        self._task = asyncio.get_running_loop().create_task(loop(), name="bridge")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
