"""Content from real training: The user's actual sessions become post drafts for Acme Coaching, in his
voice, never posted without him.

The facts come only from the lift log (sets he logged or his Garmin synced): each exercise's top set and set count,
the change since the last time he did it, and a lift PR when the top set is heavier than any day before. The draft is
plain first-person template text (no model call, so it's free and can't invent a number), with one bracketed line
for how it felt, which only the user can write. It's saved to workspace/drafts/ for his edits; Basil never posts it,
sends it or schedules it. Garmin sets it couldn't name yet are left out rather than guessed.
"""
from __future__ import annotations

import re
from datetime import date
from typing import Any

from ..localpack import L
from .lifts import UNLABELED, _fmt_w, name_variants, set_text, top_set

FOLDER = "drafts"


def _title(ex: str) -> str:
    return ex[:1].upper() + ex[1:]


class TrainingPosts:
    def __init__(self, lifts: Any, workspace: Any = None) -> None:
        self.lifts, self.workspace = lifts, workspace

    def _day(self, day: str | None) -> str | None:
        if day:
            return day
        row = self.lifts.db.one("SELECT day FROM lift_sets WHERE exercise != ? ORDER BY day DESC LIMIT 1",
                                (UNLABELED,))
        return row["day"] if row else None

    def facts(self, day: str | None = None) -> dict[str, Any]:
        """The session's real numbers: exercise by exercise, in the order he did them."""
        day = self._day(day)
        if not day:
            return {"day": None, "lifts": []}
        rows = self.lifts.db.query("SELECT exercise, weight, reps FROM lift_sets WHERE day=? AND exercise != ? "
                                   "ORDER BY created_at, id", (day, UNLABELED))
        order: list[str] = []
        by: dict[str, list[dict[str, Any]]] = {}
        for r in rows:  # "squats" (Garmin's form) and "squat" are one lift
            name = next((n for n in order if n in name_variants(r["exercise"])), r["exercise"])
            if name not in by:
                order.append(name)
            by.setdefault(name, []).append({"weight": float(r["weight"]), "reps": int(r["reps"])})
        out = []
        for ex in order:
            sets = by[ex]
            top = top_set(sets)
            prev = self.lifts.last_session(ex, day)
            change = ""
            if prev and prev.get("top"):
                pw, pr_reps = float(prev.get("top_weight") or 0), int(prev.get("top_reps") or 0)
                if top["weight"] and pw and top["weight"] != pw:
                    d = top["weight"] - pw
                    change = f"{'+' if d > 0 else '-'}{_fmt_w(abs(d))} lb on the top set since {prev['day']}"
                elif top["weight"] == pw and top["reps"] != pr_reps:
                    d = top["reps"] - pr_reps
                    change = f"{'+' if d > 0 else '-'}{abs(d)} rep{'s' if abs(d) != 1 else ''} on the top set since {prev['day']}"
            names = name_variants(ex)
            best = self.lifts.db.one(f"SELECT MAX(weight) AS w FROM lift_sets WHERE exercise IN "
                                     f"({','.join('?' * len(names))}) AND day < ?", (*names, day))
            pr = bool(top["weight"]) and best is not None and best["w"] is not None and top["weight"] > float(best["w"])
            out.append({"exercise": ex, "sets": len(sets), "top": set_text(top), "change": change, "pr": pr})
        return {"day": day, "lifts": out}

    def compose(self, facts: dict[str, Any]) -> str:
        """The draft in the user's plain first person: what he did, what moved, one line only he can write."""
        lifts = facts["lifts"]
        if not lifts:
            return ""
        prs = [f for f in lifts if f["pr"]]
        weekday = date.fromisoformat(facts["day"]).strftime("%A")  # the session's own day, never "today" by default
        if prs:
            open_line = f"New best on {prs[0]['exercise']} {weekday}: {prs[0]['top']}."
        else:
            open_line = f"{weekday}'s session: {len(lifts)} lift{'s' if len(lifts) != 1 else ''}, logged set by set."
        body = []
        for f in lifts:
            bit = f"- {_title(f['exercise'])}: {f['sets']} set{'s' if f['sets'] != 1 else ''}, top {f['top']}"
            if f["change"]:
                bit += f" ({f['change']})"
            body.append(bit)
        moved = [f for f in lifts if f["change"].startswith("+")]
        if moved:
            close = "Small jumps, every week. That's the whole method: log it, beat it, repeat."
        else:
            close = "Not every day is a jump. Showing up and logging it is how the jumps happen."
        return "\n".join([open_line, "", *body, "", "[one line on how it felt, in your words]", "", close,
                          "", L("#SmithCoaching")])

    def draft(self, day: str | None = None) -> dict[str, Any]:
        facts = self.facts(day)
        if not facts["lifts"]:
            return {"saved": False, "facts": facts, "note": "No logged sets to write from yet."}
        text = self.compose(facts)
        out: dict[str, Any] = {"saved": False, "facts": facts, "text": text}
        if self.workspace is not None:
            base, n = f"{FOLDER}/{facts['day']}-training-post", 2
            path = f"{base}.md"
            while self.workspace.path(path).exists():
                path, n = f"{base}-{n}.md", n + 1
            self.workspace.write(path, "<!-- Draft by Basil from your logged sets, for your edits. Not posted. -->\n"
                                 + text + "\n")
            out.update(saved=True, path=path)
        return out


def spoken(d: dict[str, Any]) -> str:
    if not d.get("text"):
        return "There are no logged sets to write a post from yet."
    f = d["facts"]
    prs = [x["exercise"] for x in f["lifts"] if x["pr"]]
    lead = f"a new best on {prs[0]}" if prs else f"{len(f['lifts'])} lifts"
    where = f" It's in {d['path']}," if d.get("path") else ""
    return (f"Drafted a post from {f['day']}'s session, leading with {lead}.{where} with one line left for how it "
            "felt. Nothing's posted.")


def register_trainingpost_tools(registry: Any, posts: TrainingPosts) -> None:
    from ..skills.registry import Tool, obj_schema

    async def handle(a: dict[str, Any], c: Any) -> Any:
        day = str(a.get("day") or "").strip() or None
        if day and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
            return {"error": "day is YYYY-MM-DD"}
        out = posts.draft(day)
        return {**out, "spoken": spoken(out),
                "note": "Every number is from his own lift log. It's a draft in his workspace: never post, send or "
                        "schedule it; the user posts it himself if he wants to."}

    registry.register(Tool(
        "training_post_draft",
        "Turn the user's actual training session (his logged lift sets; the latest day unless day=YYYY-MM-DD) into a "
        + L("Acme Coaching post draft") + " in his plain first person: top sets, what moved since last time, any PR, one "
        "bracketed line for how it felt. Saved to workspace drafts; never posted. Use for 'draft a post from today's "
        "workout', 'turn my session into content'.",
        obj_schema({"day": {"type": "string"}}), handle, category="cos"))
