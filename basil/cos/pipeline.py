"""Lead pipeline for Acme Coaching: every coaching conversation from first talk to trial to client.

Built on the client CRM (``cos/crm.py``) and the trial funnel (``cos/trials.py``); this adds what a pipeline
needs on top of a client list:

* **Where they came from** (``channel``: referral, gym, online, other), so the user sees which of their circles
  actually turns into trials and clients. A channel stored before (an install that had other names) is still read
  and shown under its own name; it is never rewritten.
* **Capture in one sentence**: "talked to Mike at the gym about coaching, follow up Tuesday" adds Mike as a
  lead from the gym with that note and a next touch on Tuesday (voice or chat, the user only, no model call).
* **The trial funnel moves the stage**: someone who starts a trial is at "trial"; "joined" makes them paying,
  "passed" makes them lost. The user said those things himself, so the CRM follows.
* **Stalled leads**: a lead or trial with no next touch and no contact in a week is the one that quietly goes
  cold. That's the line on the card, because it's the thing the user can't see in a list.

Names, goals and notes only. Nothing is sent to anyone.
"""
from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any

from ..localpack import L, own

PUBLIC_CHANNELS = ("referral", "gym", "online", "other")
CHANNELS = own("pipeline.channels", PUBLIC_CHANNELS)  # the private build: the owner's stored channel names
PUBLIC_LABELS = {"referral": "Referral", "gym": "Gym", "online": "Online", "other": "Other", "": "Unknown"}
LABELS = own("pipeline.labels", PUBLIC_LABELS)
PUBLIC_CHANNEL_WORDS = (
    ("referral", r"referr|friend of|sent (?:him|her|them) my way|recommended"),
    ("gym", r"\bgym\b|planet fitness|anytime fitness|crossfit"),
    ("online", r"instagram|facebook|online|website|tiktok|message(?:d)? me"),
)
_CHANNEL_WORDS = own("pipeline.channel_words", PUBLIC_CHANNEL_WORDS)
STALL_DAYS = 7
_FAMILY = {"mom", "mum", "dad", "mother", "father", "sister", "brother", "girlfriend", "aunt", "uncle", "grandma",
           "grandpa", "coach"}
_CAPTURE = re.compile(
    r"^(?:basil[, ]+)?(?:i |just )*(?:talked|spoke|chatted|met)(?: (?:to|with))? (?P<name>[a-z][a-z'-]+(?: [a-z][a-z'-]+)?)"
    r"(?: (?:at|from|after) (?:the )?(?P<where>[a-z' ]{2,40}?))?"
    r"(?:,? (?:about|re|interested in|who wants|wants)(?: some)? (?P<topic>coaching|training|personal training|a trial|lifting))"
    r"(?:[,.;]? ?(?:and )?(?:follow up|check back|touch base|text (?:him|her|them)|call (?:him|her|them))"
    r"(?: (?:on|by|in))? (?P<when>[a-z0-9: ]{3,30}))?[.!]?$", re.I)


def label(channel: str) -> str:
    """A channel's name for the card. One stored under a name this build doesn't list shows as itself."""
    return LABELS.get(channel) or (channel.title() if channel else "Unknown")


def channel_of(text: str) -> str:
    t = str(text or "").lower()
    for name, rx in _CHANNEL_WORDS:
        if re.search(rx, t):
            return name
    return ""


def ensure_columns(db: Any) -> None:
    cols = {r["name"] for r in db.query("PRAGMA table_info(clients)")}
    if "channel" not in cols:
        db.execute("ALTER TABLE clients ADD COLUMN channel TEXT NOT NULL DEFAULT ''")
    trial_cols = {r["name"] for r in db.query("PRAGMA table_info(trial_leads)")}
    if trial_cols and "crm_applied" not in trial_cols:
        db.execute("ALTER TABLE trial_leads ADD COLUMN crm_applied TEXT NOT NULL DEFAULT ''")
        # earlier views already applied what is there, many times over
        db.execute("UPDATE trial_leads SET crm_applied=CASE outcome WHEN '' THEN 'open' ELSE outcome END")


def _day_from(words: str, today: date) -> date | None:
    w = " ".join(str(words or "").lower().split())
    if not w:
        return None
    if w in ("today", "tonight"):
        return today
    if w == "tomorrow":
        return today + timedelta(days=1)
    m = re.fullmatch(r"(?:in )?(\d{1,2}|a|one|two|three) (day|days|week|weeks)", w)
    if m:
        n = {"a": 1, "one": 1, "two": 2, "three": 3}.get(m.group(1)) or int(m.group(1))
        return today + timedelta(days=n * (7 if m.group(2).startswith("week") else 1))
    if w in ("next week",):
        return today + timedelta(days=7)
    days = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
    w = re.sub(r"^next ", "", w)
    if w in days:
        return today + timedelta(days=(days.index(w) - today.weekday()) % 7 or 7)
    try:
        return date.fromisoformat(w)
    except ValueError:
        return None


class Pipeline:
    def __init__(self, db: Any, clock: Any, crm: Any, trials: Any = None) -> None:
        self.db, self.clock, self.crm, self.trials = db, clock, crm, trials
        ensure_columns(db)

    def _today(self) -> date:
        return self.clock.now().date()

    def set_channel(self, cid: int, channel: str) -> dict[str, Any]:
        channel = str(channel or "").lower()
        if channel not in CHANNELS:
            raise ValueError("channel: " + ", ".join(CHANNELS))
        if self.crm.get(cid) is None:
            raise KeyError(f"no client {cid}")
        self.db.execute("UPDATE clients SET channel=? WHERE id=?", (channel, int(cid)))
        return self.crm.get(cid)

    # ------------------------------------------------------------------ the trial funnel moves the stage
    def sync_trials(self) -> list[str]:
        """Each trial result moves the person once. What the user changes or removes afterwards stays that way."""
        if self.trials is None:
            return []
        newest: dict[str, Any] = {}
        for t in self.db.query("SELECT id, name, outcome, crm_applied FROM trial_leads ORDER BY start, id"):
            newest[t["name"].lower()] = t
        moved = []
        for t in newest.values():
            state = t["outcome"] or "open"
            if t["crm_applied"] == state:
                continue
            person = self.crm.find(t["name"])
            want = {"joined": "paying", "passed": "lost"}.get(state, "trial")
            if person is None:
                if not t["crm_applied"]:  # seen before and gone now: The user removed them
                    self.crm.add(t["name"], stage=want)
                    moved.append(f"{t['name']} → {want}")
            else:
                order = {"lead": 0, "trial": 1, "paying": 2, "alumni": 3, "lost": 3}
                stage = person["stage"]
                # an old passed trial never undoes a client; a new trial or a join brings a past one back
                back = stage in ("lost", "alumni") and want in ("trial", "paying")
                forward = order[want] > order.get(stage, 0) and (want != "lost" or stage in ("lead", "trial"))
                if forward or back:
                    self.crm.update(person["id"], stage=want)
                    moved.append(f"{person['name']} → {want}")
            self.db.execute("UPDATE trial_leads SET crm_applied=? WHERE id=?", (state, t["id"]))
        return moved

    # ------------------------------------------------------------------ one-sentence capture
    def _known_person(self, name: str) -> bool:
        try:
            return self.crm.db.one("SELECT 1 AS x FROM people WHERE name=? COLLATE NOCASE", (name,)) is not None
        except Exception:  # noqa: BLE001  (no people table)
            return False

    def capture(self, text: str) -> dict[str, Any] | None:
        m = _CAPTURE.match(" ".join(str(text or "").split()))
        if not m:
            return None
        name = " ".join(w[:1].upper() + w[1:] for w in m.group("name").split())
        if name.lower() in ("him", "her", "them", "someone", "a guy", "a lady", "the"):
            return None
        # family and the user's own people talking about training aren't leads, unless he says coaching or a trial
        first = name.split()[0].lower()
        known = first in _FAMILY or self._known_person(name)
        if (first in ("my", "the") or known) and m.group("topic").lower() not in ("coaching", "a trial"):
            return None
        where = (m.group("where") or "").strip()
        channel = channel_of(where) or channel_of(text) or ("other" if where else "")
        when = _day_from(m.group("when") or "", self._today())
        note = f"Talked {'at ' + where + ' ' if where else ''}about {m.group('topic').lower()}"
        person = self.crm.find(name)
        if person is None:
            person = self.crm.add(name, stage="lead", note=note)
            new = True
        else:
            person = self.crm.update(person["id"], note=note)
            new = False
        if channel and not person.get("channel"):
            person = self.set_channel(person["id"], channel)
        if when is not None:
            person = self.crm.update(person["id"], next_touch=when.isoformat(), next_what="follow up")
        return {"client": person, "new": new, "channel": channel, "follow_up": when.isoformat() if when else ""}

    def spoken(self, out: dict[str, Any]) -> str:
        c = out["client"]
        src = f" from {label(out['channel'])}" if out["channel"] else ""
        head = f"{c['name']} is on your pipeline as a lead{src}." if out["new"] else f"Noted on {c['name']}'s card."
        if out["follow_up"]:
            day = date.fromisoformat(out["follow_up"])
            head += f" Follow-up {day:%A}."
        else:
            head += " No follow-up date yet: a lead without one is the one that goes cold."
        return head

    # ------------------------------------------------------------------ the view
    def view(self) -> dict[str, Any]:
        self.sync_trials()
        today = self._today()
        board = self.crm.board()
        rows = board["clients"]
        by: dict[str, dict[str, int]] = {}
        for r in rows:
            ch = r.get("channel") or ""
            slot = by.setdefault(ch, {"lead": 0, "trial": 0, "paying": 0, "alumni": 0, "lost": 0, "total": 0})
            slot[r["stage"]] = slot.get(r["stage"], 0) + 1
            slot["total"] += 1
        channels = []
        for ch, s in sorted(by.items(), key=lambda kv: (-kv[1]["paying"], -kv[1]["total"], kv[0])):
            got_trial = s["trial"] + s["paying"] + s["alumni"]
            channels.append({"channel": ch, "label": label(ch), **s,
                             "to_trial": round(got_trial / s["total"], 2) if s["total"] else None,
                             "to_paying": round((s["paying"] + s["alumni"]) / s["total"], 2) if s["total"] else None})
        stalled = []
        for r in rows:
            if r["stage"] not in ("lead", "trial") or r.get("next_touch"):
                continue
            last = date.fromisoformat(r["last_touch"]) if r.get("last_touch") else today
            idle = (today - last).days
            if idle >= STALL_DAYS:
                stalled.append({"id": r["id"], "name": r["name"], "stage": r["stage"], "days": idle,
                                "channel": label(r.get("channel") or "")})
        stalled.sort(key=lambda s: -s["days"])
        open_n = sum(1 for r in rows if r["stage"] in ("lead", "trial"))
        parts = []
        if stalled:
            s = stalled[0]
            parts.append(f"{s['name']} ({s['stage']}) has no next touch and no contact in {s['days']} days"
                         + (f"; {len(stalled) - 1} more like that" if len(stalled) > 1 else ""))
        best = next((c for c in channels if c["paying"] and c["channel"]), None)
        if best and len([c for c in channels if c["total"] >= 2]) >= 2:
            parts.append(f"{best['label']} has turned the most conversations into clients ({best['paying']} of {best['total']})")
        return {"channels": channels, "stalled": stalled, "open": open_n, "due": board["due"],
                "line": "; ".join(parts), "labels": LABELS, "options": list(CHANNELS)}


def register_pipeline_tools(registry: Any, pipeline: Pipeline) -> None:
    from ..skills.registry import Tool, obj_schema

    async def lead_pipeline(a: dict[str, Any], c: Any) -> Any:
        return pipeline.view()

    async def lead_capture(a: dict[str, Any], c: Any) -> Any:
        from ..security import PERSON_SOURCES

        if getattr(c, "source", "") not in PERSON_SOURCES:
            raise PermissionError("only the user adds leads")
        if a.get("id") and a.get("channel"):
            return pipeline.set_channel(int(a["id"]), str(a["channel"]))
        out = pipeline.capture(str(a.get("sentence", "")))
        if out is None:
            raise ValueError("say it like: talked to Mike at the gym about coaching, follow up Tuesday")
        return {**out, "said": pipeline.spoken(out)}

    registry.register(Tool(
        "lead_pipeline", L("Acme Coaching lead pipeline:") + " conversations by where they came from (" + ", ".join(CHANNELS) + "), how many reached a trial and became clients, stalled leads (no next "
        "touch, no contact in a week) and touches due.", obj_schema({}), lead_pipeline))
    registry.register(Tool(
        "lead_capture", "Add or note a coaching conversation from one sentence in the user's words ('talked to Mike at the "
        "gym about coaching, follow up Tuesday'), or set where a client came from (id + channel). The user only.",
        obj_schema({"sentence": {"type": "string"}, "id": {"type": "integer"},
                    "channel": {"type": "string", "enum": list(CHANNELS)}}), lead_capture))
