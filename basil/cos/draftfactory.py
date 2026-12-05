"""Draft factory: one ask, one finished deliverable in the workspace, formatted and ready for the user's edits.

    "Basil, draft a coaching offer one-pager for veteran strength coaching"
    → workspace/drafts/<date>-offer-one-pager-veteran-strength-coaching.md

Four kinds, each with the sections a finished piece needs: a coaching offer one-pager, flyer copy, a
client onboarding packet and talking points. One model call per draft (the local brain first when the background
switch says so, else Claude at medium effort), and the cost is shown. The model is told never to invent facts:
prices, dates, phone numbers, stats and quotes it wasn't given become [brackets] for the user to fill. A draft missing
any required section is completed with labelled placeholders rather than passed off as finished; with no model
reachable the user gets the labelled skeleton, never fake copy. It writes only inside the workspace and sends nothing.
"""
from __future__ import annotations

from ._extra import extra

import logging
import re
from datetime import date
from typing import Any

log = logging.getLogger(__name__)

PURPOSE = "draft-factory"
FOLDER = "drafts"

KINDS: dict[str, dict[str, Any]] = {
    "offer": {"title": "Coaching offer one-pager", "slug": "offer-one-pager",
              "words": r"(coaching )?offer( one[- ]pager)?|one[- ]pager",
              "sections": ["Who it's for", "The promise", "What's included", "How it works", "Investment",
                           "Next step"]},
    "flyer": {"title": "Flyer copy", "slug": "flyer", "words": r"flyer( copy)?",
              "sections": ["Headline", "Why it matters", "Highlights", "About me", "Call to action"]},
    "onboarding": {"title": "Client onboarding packet", "slug": "onboarding-packet",
                   "words": r"(client )?onboarding( packet)?|welcome packet",
                   "sections": ["Welcome", "What to expect", "First two weeks", "Intake questions",
                                "Policies", "How to reach me"]},
    "talking_points": {"title": "Talking points", "slug": "talking-points", "words": r"talking points",
                       "sections": ["Core message", "Three points", "Likely questions", "Close"]},
}
KINDS["flyer"].update(extra("draftfactory.flyer", {}))

PROMPT = """You draft finished deliverables for the user. Their goals and projects are in the profile you are given.
Write the piece in Markdown, in the user's plain, direct voice, ready for them to edit and use.
Use exactly these level-2 headings, in this order: {sections}. Keep it tight: a one-pager fits one page.
Never invent facts. Any price, date, phone number, email, address, statistic, credential, quote or name you were
not given becomes a [bracketed placeholder] for the user. No financial or investment claims. Output only the Markdown."""

VOICE = re.compile(r"^\W*(?:hey\s+)?(?:basil\W+)?(?:please\s+)?(?:draft|write|make)(?:\s+me)?\s+(?:up\s+)?"
                   r"(?:(?:an|a|the|some|my)\s+)?(?P<what>[a-z' -]+?)\s+(?:for|about|on)\s+(?P<brief>.{3,})$", re.I)


def kind_from(words: str) -> str | None:
    w = " ".join(str(words or "").lower().split())
    for key, k in KINDS.items():
        if re.fullmatch(rf"(?:{k['words']})", w):
            return key
    return None


def parse_request(text: str) -> tuple[str, str] | None:
    """ "draft a flyer about safer school routes" → ("flyer", "safer school routes")."""
    m = VOICE.match(str(text or "").strip().rstrip(".!?"))
    if not m:
        return None
    kind = kind_from(m.group("what"))
    return (kind, m.group("brief").strip()) if kind else None


def slugify(text: str, n: int = 6) -> str:
    words = re.findall(r"[a-z0-9]+", str(text).lower())[:n]
    return "-".join(words) or "draft"


def skeleton(kind: str, brief: str) -> str:
    k = KINDS[kind]
    body = "\n\n".join(f"## {s}\n\n[{s.lower()}: to write]" for s in k["sections"])
    return f"# {k['title']}: {brief}\n\n{body}\n"


def complete(kind: str, brief: str, text: str) -> tuple[str, list[str]]:
    """The model's Markdown with any missing required section added as a labelled placeholder."""
    text = str(text or "").strip()
    text = re.sub(r"^```(?:markdown|md)?\s*|\s*```$", "", text).strip()
    if not text.lstrip().startswith("# "):
        text = f"# {KINDS[kind]['title']}: {brief}\n\n{text}"
    have = {h.strip().lower() for h in re.findall(r"^##\s+(.+?)\s*$", text, re.M)}
    missing = [s for s in KINDS[kind]["sections"] if s.lower() not in have]
    for s in missing:
        text += f"\n\n## {s}\n\n[{s.lower()}: Basil didn't write this part; to write]"
    return text.strip() + "\n", missing


class DraftFactory:
    def __init__(self, workspace: Any, brain: Any = None, today: Any = date.today) -> None:
        self.workspace = workspace
        self.brain = brain
        self.today = today

    async def _model(self, kind: str, brief: str) -> tuple[str | None, float, str]:
        if self.brain is None:
            return None, 0.0, "none"
        from ..brain.jobs import job_model, record_job, try_local

        system = PROMPT.format(sections=", ".join(KINDS[kind]["sections"]))
        user = f"<kind>{KINDS[kind]['title']}</kind>\n<brief>{brief[:600]}</brief>"
        local = await try_local(self.brain, PURPOSE, system, user, 1800)
        if local and local.strip():
            return local, 0.0, "local"
        if not getattr(self.brain, "available", False):
            return None, 0.0, "none"
        from ..brain.replies import cut_off, room, text_of

        model = job_model(self.brain, self.brain.settings.model)
        resp = await self.brain.client.messages.create(  # about 1,800 tokens of draft, plus room to think first
            model=model, max_tokens=room(1800, "medium"), system=system, output_config={"effort": "medium"},
            messages=[{"role": "user", "content": user}])
        cost = 0.0
        ledger = getattr(self.brain, "ledger", None)
        if ledger is not None:
            try:
                cost = float(ledger.record(getattr(resp, "model", None) or model, getattr(resp, "usage", None),
                                           PURPOSE) or 0.0)
            except Exception:  # noqa: BLE001
                log.debug("draft factory: ledger failed", exc_info=True)
        record_job(self.brain, PURPOSE, "claude", cost)
        text = text_of(resp)
        if text and cut_off(resp):  # ran into the cap mid-draft: say where, in the file's own bracket style
            text += "\n\n[cut off here: Basil ran out of room; to finish]"
        return text, round(cost, 4), "claude"

    def _path(self, kind: str, brief: str) -> str:
        base = f"{FOLDER}/{self.today().isoformat()}-{KINDS[kind]['slug']}-{slugify(brief)}"
        path, n = f"{base}.md", 2
        while self.workspace.path(path).exists():
            path, n = f"{base}-{n}.md", n + 1
        return path

    async def make(self, kind: str, brief: str) -> dict[str, Any]:
        if kind not in KINDS:
            raise ValueError("kinds: " + ", ".join(KINDS))
        brief = " ".join(str(brief or "").split())[:600]
        if len(brief) < 3:
            raise ValueError("say what it's for, in a few words")
        try:
            raw, cost, mind = await self._model(kind, brief)
        except Exception as exc:  # noqa: BLE001 - a skeleton beats nothing, and it says so
            log.warning("draft factory model call failed: %s", exc)
            raw, cost, mind = None, 0.0, "none"
        if raw:
            text, missing = complete(kind, brief, raw)
            note = f"{len(missing)} section{'s' if len(missing) != 1 else ''} left for you" if missing else ""
        else:
            text, missing = skeleton(kind, brief), list(KINDS[kind]["sections"])
            note = "No model was reachable, so this is the outline with each section to write."
        header = f"<!-- Draft by Basil for the user's edits · {KINDS[kind]['title']} · {mind} · ${cost:.3f} -->\n"
        path = self._path(kind, brief)
        self.workspace.write(path, header + text)
        placeholders = len(re.findall(r"\[[^\]\n]{2,80}\]", text))
        return {"path": path, "kind": kind, "title": KINDS[kind]["title"], "words": len(text.split()),
                "placeholders": placeholders, "missing": missing, "mind": mind, "cost": cost, "note": note}


def spoken(d: dict[str, Any]) -> str:
    fill = f", with {d['placeholders']} bracketed spots for facts only you know" if d["placeholders"] else ""
    cost = f" Cost ${d['cost']:.2f}." if d["cost"] >= 0.005 else ""
    extra = f" {d['note'].rstrip('.')}." if d.get("note") else ""
    return f"Drafted your {d['title'].lower()}: {d['path']} in the workspace, {d['words']} words{fill}.{extra}{cost}"


def register_draft_tools(registry: Any, factory: DraftFactory) -> None:
    from ..skills.registry import Tool, obj_schema

    async def draft_factory(a: dict[str, Any], c: Any) -> Any:
        try:
            out = await factory.make(str(a.get("kind") or ""), str(a.get("brief") or ""))
        except ValueError as exc:
            return {"error": str(exc)}
        return {**out, "say": spoken(out)}

    registry.register(Tool(
        "draft_factory", "Write one finished deliverable into the workspace's drafts folder, formatted and ready for "
        "the user's edits: offer (coaching offer one-pager), flyer (flyer copy), onboarding (client onboarding "
        "packet) or talking_points. brief = what it's for. Unknown facts come back as [brackets]; nothing is sent.",
        obj_schema({"kind": {"type": "string", "enum": list(KINDS)}, "brief": {"type": "string"}}, ["kind", "brief"]),
        draft_factory, category="info", timeout_s=180))
