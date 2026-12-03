"""The user's requests for Claude Code (basil/claude_inbox.py), as the overnight builder works them.

The user says "Basil, tell Claude to ..." and says yes to the read-back; the request waits in data/claude_requests/.
scripts/next_task.py prints the oldest one ahead of the roadmap. Then:

    .venv\\Scripts\\python.exe scripts\\claude_inbox.py start <id>                    claim it before building
    .venv\\Scripts\\python.exe scripts\\claude_inbox.py done <id> --summary "..."     what changed for the user, 1-2 sentences
    .venv\\Scripts\\python.exe scripts\\claude_inbox.py failed <id> --summary "..."   why it didn't work (rolled back)
    .venv\\Scripts\\python.exe scripts\\claude_inbox.py needs-you <id> --summary "..." the one question for the user
    .venv\\Scripts\\python.exe scripts\\claude_inbox.py hold <id> --summary "..."      not tonight (off limits): why
    .venv\\Scripts\\python.exe scripts\\claude_inbox.py next                          the request to take now, in full
    .venv\\Scripts\\python.exe scripts\\claude_inbox.py list                          every request, newest first

Basil reads the closed request within a minute and tells the user, so the summary is written to him ("The Today card's
text is bigger now: 18 px instead of 15."). Exit codes: 0 done, 2 usage, 4 no such request, 5 not allowed now.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from basil.claude_inbox import ClaudeInbox, builder_brief  # noqa: E402


def inbox_here() -> ClaudeInbox:
    return ClaudeInbox(ROOT / "data" / "claude_requests", ROOT / "CHANGELOG_AUTO.md")


def main(argv: list[str] | None = None, inbox: ClaudeInbox | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    except (AttributeError, ValueError):
        pass
    ap = argparse.ArgumentParser(prog="claude_inbox.py", description="the user's requests for Claude Code.")
    ap.add_argument("command", choices=["list", "next", "start", "done", "failed", "needs-you", "hold"])
    ap.add_argument("id", nargs="?", default="")
    ap.add_argument("--summary", default="", help="for done/failed/needs-you: the sentence Basil tells the user")
    try:
        args = ap.parse_args(argv)
    except SystemExit:
        return 2
    box = inbox or inbox_here()
    if args.command == "list":
        recs = box.all()
        if not recs:
            print("No requests yet.")
        for r in recs:
            tail = f" · {r['summary']}" if r.get("summary") else ""
            print(f"{r['id']}  {str(r.get('status')).replace('_', ' '):9}  {r['request'][:90]}{tail}")
        return 0
    if args.command == "next":
        box.reconcile()
        queue = box.queue()
        print(builder_brief(queue[0]) if queue else "EMPTY: no requests from the user are waiting.")
        return 0
    if not args.id:
        print(f"{args.command} needs a request id (see: claude_inbox.py list)")
        return 2
    try:
        if args.command == "start":
            rec = box.claim(args.id, label="overnight builder")
            print(f"STARTED {rec['id']} (run {rec['attempts']}). Close it with done, failed or needs-you when you're done.")
            return 0
        if not args.summary.strip():
            print(f"{args.command} needs --summary \"...\": the sentence Basil says to the user")
            return 2
        if args.command == "hold":
            rec = box.hold(args.id, args.summary)
            print(f"HELD {rec['id']}: it stays queued and comes back the next night. Basil tells the user why.")
            return 0
        rec = box.close(args.id, args.command, args.summary)
    except KeyError as exc:
        print(f"NO SUCH REQUEST: {exc.args[0] if exc.args else args.id}")
        return 4
    except ValueError as exc:
        print(f"NOT NOW: {exc}")
        return 5
    print(f"CLOSED {rec['id']} as {str(rec['status']).replace('_', ' ')}. Basil tells the user within a minute.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
