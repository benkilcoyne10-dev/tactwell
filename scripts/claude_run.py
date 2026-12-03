"""Claude Code runs that Basil starts in the daytime (basil/claude_runner.py has the details).

    .venv\\Scripts\\python.exe scripts\\claude_run.py login              sign the Claude Code CLI in (the user approves it)
    .venv\\Scripts\\python.exe scripts\\claude_run.py check              signed in? plus a no-tools "reply OK" run
    .venv\\Scripts\\python.exe scripts\\claude_run.py run <id> --mode auto   one request, as Basil starts it
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from basil.claude_runner import cli_main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(cli_main(sys.argv[1:]))
