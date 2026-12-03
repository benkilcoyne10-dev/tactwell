"""HUD 2.0 leftovers, Tasks → Inbox: the icon-tile header, and no walls of text above the mail."""
from __future__ import annotations

import re
from pathlib import Path

SRC = (Path(__file__).resolve().parent.parent / "hud" / "src" / "components" / "InboxActions.tsx").read_text(
    encoding="utf-8")


def test_inbox_has_the_design_system_header() -> None:
    assert '<TileHead icon="send" hue="sky" title="From your inbox">' in SRC
    assert 'import { TileHead } from "./Tile";' in SRC
    assert '<span className="label">From your inbox</span>' not in SRC


def test_inbox_status_lines_are_one_line_each() -> None:
    """The two-sentence "not set up" paragraph is one line; "last checked" lives on the Check now button."""
    assert "Connect Gmail (read-only) for automatic checks every 15 minutes." not in SRC
    assert "Gmail isn't linked: mail arrives when a Claude session sends it in." in SRC
    assert "Last checked your Gmail" not in SRC and "`Checked ${timeAgo(data.last_scan)}`" in SRC
    paragraphs = re.findall(r"<p className=\"[^\"]*\">([^<{]+)</p>", SRC)
    assert all(text.count(". ") == 0 for text in paragraphs)  # no multi-sentence paragraphs left


def test_reply_send_still_needs_a_tap_and_a_confirm() -> None:
    """The restyle didn't touch the send gate: a reply sends only after window.confirm on the user's tap."""
    # it names the exact address the reply goes to, and sends that one (security review follow-up, Nov 30)
    assert "window.confirm(`Send this reply to ${to}?" in SRC
    assert SRC.index("window.confirm(`Send this reply") < SRC.index("/send`, { draft, to }")
