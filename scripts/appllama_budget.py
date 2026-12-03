"""How many Appllama credits tonight's runs should spend on design research before the month's credits reset.

    .venv\\Scripts\\python.exe scripts\\appllama_budget.py --left 1421 --resets 2026-12-28

Take --left ("remaining") and --resets ("resets_on", a UTC date) from Appllama's get_credits tool, which is free.

Front-loaded since Nov 29 (the user: "use up applama now", after "lets make sure we use up those credit" on Nov 28):
tonight's target is everything that's left, up to Appllama's daily limit of 400 calls, so the month's credits go into
the research bank (hud/research/) in the first nights instead of trickling out. Each HUD or app build may spend up to
BUILD_SHARE on what it needs, and the every-night design study (22-nightly-design-study) up to STUDY_SHARE on the
next items in the queue. What tonight's entries already spent comes from their "Appllama: N credits" notes in
CHANGELOG_AUTO.md. Credits only ever go to screens and flows a real item needs: never a sweep of the catalog to use
them up (Appllama's terms).
"""
from __future__ import annotations

import argparse
import re
import sys
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from basil.roadmap import night_of, parse_runs  # noqa: E402

PER_DAY = 400  # Appllama's limits: 400 calls a day, 90 a minute, 1 credit a call (get_credits is free)
PER_MINUTE = 90
# one HUD or app build: two or three apps' flows walked whole (list_app_screens shows 10 screens a credit), a few
# searches, a dozen screens opened full size
BUILD_SHARE = 40
# the every-night design study: the next few uncovered items in the queue, each with its best apps walked whole
STUDY_SHARE = 150
# "Appllama: 18 credits (1,467 left)" is one item's spend; "Appllama: 8 credits tonight in all" is a running total
SPENT = re.compile(r"\bAppllama:\s*(\d[\d,]*)\s+credits?\b(?!\s+(?:tonight|in all|so far|total))", re.I)
START = time(21, 0)


def nights_left(now: datetime, reset_local: datetime) -> int:
    """Builder nights (each starting 9 PM) that start before the reset, tonight included."""
    night = night_of(now)
    if now.hour >= 12:  # last night is over: the next start is today's
        night = max(night, now.date())
    n = 0
    while datetime.combine(night + timedelta(days=n), START) < reset_local:
        n += 1
    return max(1, n)


def spent_tonight(changelog: str, now: datetime) -> int:
    """Credits tonight's entries logged as "Appllama: N credits" (in Notes, or anywhere in the entry)."""
    since = datetime.combine(night_of(now), START).strftime("%Y-%m-%d %H:%M")
    total = 0
    lines = changelog.splitlines()
    starts = [n for n, line in enumerate(lines) if line.startswith("### ")] + [len(lines)]
    tonight = {(r["at"], r["id"]) for r in parse_runs(changelog) if r["at"] >= since}
    for a, b in zip(starts, starts[1:]):
        head = lines[a]
        if not any(at in head and f"({item})" in head for at, item in tonight):
            continue
        total += sum(int(m.group(1).replace(",", "")) for m in SPENT.finditer("\n".join(lines[a + 1:b])))
    return total


def budget(left: int, resets: date, now: datetime, changelog: str = "",
           reset_local: datetime | None = None) -> dict[str, int | str]:
    """Tonight's target (all that's left, up to the daily limit) and what's left of it. reset_local is the reset in
    this PC's time (worked out from the UTC date when not given)."""
    if reset_local is None:
        reset_local = datetime.combine(resets, time(0), tzinfo=timezone.utc).astimezone().replace(tzinfo=None)
    spent = spent_tonight(changelog, now) if changelog else 0
    target = min(PER_DAY, left + spent)
    remaining = max(0, min(target - spent, left))
    return {"left": left, "nights": nights_left(now, reset_local), "target": target, "spent": spent,
            "tonight_left": remaining, "item": min(remaining, BUILD_SHARE), "study": min(remaining, STUDY_SHARE),
            "reset_local": f"{reset_local:%a %b} {reset_local.day}, {reset_local:%I %p}".replace(" 0", " ")}


def render(b: dict[str, int | str], resets: date) -> str:
    out = [f"Appllama: {b['left']:,} credits left, resetting {resets.isoformat()} UTC ({b['reset_local']} here): "
           f"{b['nights']} night{'' if b['nights'] == 1 else 's'} left, tonight included. Front-loaded (the user: "
           f"\"use up applama now\"): tonight may use all of it, up to the daily limit.",
           f"Tonight's target: {b['target']} credits; tonight's entries spent {b['spent']} so far, so "
           f"{b['tonight_left']} are left for tonight."]
    if not b["left"]:
        out.append(f"This month's credits are spent: build from hud/DESIGN.md and hud/research/ (they reset "
                   f"{resets.isoformat()}).")
    elif b["tonight_left"]:
        out.append(f"This build: up to {b['item']}. The nightly design study: up to {b['study']}. Only on the "
                   f"flows and full-size screens a real item needs (check hud/research/INDEX.md first; never buy the "
                   f"same screens twice). Look at them with scripts/appllama_sheet.py. Stay under {PER_MINUTE} calls "
                   f"a minute and {PER_DAY} a day.")
        out.append(f'Log it in the entry\'s Notes as "Appllama: <N> credits (<left after> left)".')
    else:
        out.append("Tonight's budget is spent (the daily limit): build from hud/DESIGN.md and hud/research/ "
                   "(tomorrow night gets the rest).")
    return "\n".join(out)


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="Tonight's Appllama credit budget for design research.")
    ap.add_argument("--left", type=int, required=True, help='"remaining" from get_credits')
    ap.add_argument("--resets", type=date.fromisoformat, required=True, help='"resets_on" from get_credits (UTC)')
    args = ap.parse_args()
    log = ROOT / "CHANGELOG_AUTO.md"
    text = log.read_text(encoding="utf-8") if log.is_file() else ""
    print(render(budget(args.left, args.resets, datetime.now(), text), args.resets))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
