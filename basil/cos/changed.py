"""What changed since yesterday: one line for Today, built from what really happened in the last 24 hours.

Steps the user finished (tasks marked done), replies that came in (loops where someone owed him closing), and a
health shift worth knowing (last night's sleep or resting heart rate off his own 7-day average). Only real
Garmin rows count for health; demo and simulator data never do. Nothing to say means an empty line, not filler.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any

DAY_S = 24 * 3600


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def health_shift(db: Any, today: date) -> str:
    rows = db.query("SELECT date, sleep_hours, resting_hr FROM health_daily WHERE source='garmin' "
                    "AND date >= ? AND date <= ? ORDER BY date DESC", ((today - timedelta(days=8)).isoformat(),
                                                                      today.isoformat()))
    if len(rows) < 4 or rows[0]["date"] < (today - timedelta(days=1)).isoformat():
        return ""  # an unsynced watch: days-old numbers are not "since yesterday"
    last, prior = rows[0], rows[1:8]
    parts: list[str] = []
    sleeps = [r["sleep_hours"] for r in prior if r["sleep_hours"]]
    if last["sleep_hours"] and len(sleeps) >= 3:
        avg = sum(sleeps) / len(sleeps)
        d = last["sleep_hours"] - avg
        if abs(d) >= 1.0:
            parts.append(f"slept {last['sleep_hours']:.1f} h, {abs(d):.1f} h {'over' if d > 0 else 'under'} your week")
    hrs = [r["resting_hr"] for r in prior if r["resting_hr"]]
    if last["resting_hr"] and len(hrs) >= 3:
        avg = sum(hrs) / len(hrs)
        if last["resting_hr"] - avg >= 5:
            parts.append(f"resting HR {int(last['resting_hr'])}, {int(last['resting_hr'] - avg)} above your week")
    return " and ".join(parts)


def since_yesterday(db: Any, now_ts: float, today: date) -> dict[str, Any]:
    since = now_ts - DAY_S
    done = db.query("SELECT title FROM tasks WHERE state='done' AND done_at >= ? ORDER BY done_at DESC", (since,))
    replies = db.query("SELECT what, who FROM open_loops WHERE direction='owed_to_me' AND status='closed' "
                       "AND closed_at >= ? ORDER BY closed_at DESC", (since,))
    items: list[dict[str, Any]] = []
    try:  # mail that matters, from the inbox agent; real Gmail only (the fixture inbox never counts)
        mail = db.query("SELECT sender, subject, summary FROM inbox_items WHERE kind IN "
                        "('action','reply_needed','deadline') AND source IN ('google','gmail') AND created_at >= ? "
                        "AND status NOT IN ('handled','dismissed','expired') AND COALESCE(replied,'')='' "
                        "ORDER BY created_at DESC", (since,))
    except Exception:  # noqa: BLE001  (inbox agent's table not created yet)
        mail = []
    if mail:
        m = mail[0]
        sender = str(m["sender"] or "").split("<")[0].strip().strip('"') or "someone"
        items.append({"kind": "mail", "text": f"mail from {sender} needs you ({m['summary'] or m['subject']})"
                      if len(mail) == 1 else f"{_plural(len(mail), 'email')} need you ({sender} latest)"})
    if done:
        first = done[0]["title"]
        items.append({"kind": "done", "text": f"finished {first}" if len(done) == 1
                      else f"finished {_plural(len(done), 'step')} ({first} last)"})
    if replies:
        r = replies[0]
        # a loop can be closed by a reply or by the user marking it done, so only "closed" is said
        what = f"{r['what']} from {r['who']}" if r["who"] else r["what"]
        items.append({"kind": "reply", "text": f"{what} is closed" if len(replies) == 1
                      else f"{len(replies)} things you were waiting on are closed ({r['who'] or r['what']} last)"})
    shift = health_shift(db, today)
    if shift:
        items.append({"kind": "health", "text": shift})
    text = ""
    if items:
        line = "; ".join(i["text"] for i in items)
        text = "Since yesterday: " + line[0].lower() + line[1:] + "."
    return {"items": items, "text": text}
