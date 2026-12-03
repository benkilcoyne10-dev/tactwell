"""Draft factory: one ask -> a finished, formatted deliverable in workspace/drafts; required sections always there;
unknown facts stay [bracketed]; no model -> a labelled outline, never fake copy. Fake brain only, no network."""
from __future__ import annotations

from datetime import date
from types import SimpleNamespace
from typing import Any

from basil.cos.draftfactory import KINDS, DraftFactory, complete, parse_request, register_draft_tools, spoken
from basil.skills.registry import ToolRegistry
from basil.tools.files import Workspace

OFFER_MD = """```markdown
# Coaching offer: veteran strength coaching

## Who it's for
Veterans in Springfield getting back under the bar.

## The promise
Stronger in 12 weeks.

## What's included
Programming, two check-ins a week.

## How it works
Start with an intake call.

## Investment
[price per month]
```"""


class _Client:
    def __init__(self, text: str) -> None:
        self.text = text
        self.calls: list[dict[str, Any]] = []

    async def create(self, **kw: Any) -> dict[str, Any]:
        self.calls.append(kw)
        return {"model": kw["model"], "content": [{"type": "text", "text": self.text}], "usage": None}


def _brain(text: str) -> Any:
    client = _Client(text)
    return SimpleNamespace(available=True, settings=SimpleNamespace(model="claude-opus-5-5"),
                           client=SimpleNamespace(messages=client), background_mode=lambda: "claude"), client


def test_parse_request() -> None:
    assert parse_request("Basil, draft a campaign flyer about safer school routes") == ("flyer", "safer school routes")
    assert parse_request("write me talking points for the Dec 9 board meeting.") == \
        ("talking_points", "the Dec 9 board meeting")
    assert parse_request("make an onboarding packet for new lacrosse clients")[0] == "onboarding"  # type: ignore[index]
    assert parse_request("draft a reply to Dana about Tuesday") is None  # not a factory kind
    assert parse_request("what's the weather") is None


async def test_make_writes_a_finished_draft_with_every_section(tmp_path) -> None:  # type: ignore[no-untyped-def]
    ws = Workspace(tmp_path)
    brain, client = _brain(OFFER_MD)
    factory = DraftFactory(ws, brain, lambda: date(2026, 12, 2))
    out = await factory.make("offer", "veteran strength coaching")
    assert out["path"] == "drafts/2026-12-02-offer-one-pager-veteran-strength-coaching.md"
    text = (tmp_path / out["path"]).read_text(encoding="utf-8")
    assert text.startswith("<!-- Draft by Basil for the user's edits") and "```" not in text
    assert out["missing"] == ["Next step"] and "## Next step" in text  # added, labelled, not faked
    assert out["placeholders"] >= 2 and out["mind"] == "claude"
    assert "Never invent facts" in client.calls[0]["system"] and "Investment, Next step" in client.calls[0]["system"]
    again = await factory.make("offer", "veteran strength coaching")
    assert again["path"].endswith("-2.md")  # never overwrites the user's edited copy
    assert spoken(out).startswith("Drafted your coaching offer one-pager: drafts/2026-12-02-offer-one-pager")


async def test_a_draft_that_ran_out_of_room_says_where(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """The model thinks before it writes, and that counts toward the cap. A draft that hits it gets a marked cut,
    in the file's own bracket style, and the sections it never reached are added as usual."""
    ws = Workspace(tmp_path)
    brain, client = _brain("# Coaching offer one-pager: veteran strength coaching\n\n## Who it's for\n\nVeterans who wa")

    async def cut(**kw: Any) -> dict[str, Any]:
        client.calls.append(kw)
        return {"model": kw["model"], "usage": None, "stop_reason": "max_tokens",
                "content": [{"type": "thinking", "thinking": "", "signature": "s"}, {"type": "text", "text": client.text}]}

    client.create = cut  # type: ignore[method-assign]
    out = await DraftFactory(ws, brain, lambda: date(2026, 12, 2)).make("offer", "veteran strength coaching")
    text = (tmp_path / out["path"]).read_text(encoding="utf-8")
    assert "[cut off here: Basil ran out of room; to finish]" in text and out["missing"]
    assert client.calls[0]["max_tokens"] >= 5000 and client.calls[0]["output_config"] == {"effort": "medium"}


async def test_no_model_gives_a_labelled_outline_and_tool_validates(tmp_path) -> None:  # type: ignore[no-untyped-def]
    ws = Workspace(tmp_path)
    factory = DraftFactory(ws, None, lambda: date(2026, 12, 2))
    out = await factory.make("talking_points", "Dec 9 board meeting")
    text = (tmp_path / out["path"]).read_text(encoding="utf-8")
    assert out["mind"] == "none" and out["missing"] == KINDS["talking_points"]["sections"]
    assert "No model was reachable" in out["note"] and "[core message: to write]" in text
    reg = ToolRegistry()
    register_draft_tools(reg, factory)
    tool = reg.get("draft_factory")
    assert "error" in await tool.handler({"kind": "press_release", "brief": "x y z"}, SimpleNamespace(source="chat"))
    assert "error" in await tool.handler({"kind": "flyer", "brief": ""}, SimpleNamespace(source="chat"))


def test_complete_keeps_order_and_title() -> None:
    text, missing = complete("flyer", "safer routes", "## Headline\nVote the user\n\n## Call to action\n[date]")
    assert text.startswith("# Campaign flyer copy: safer routes") and missing == ["Why I'm running", "Priorities",
                                                                                  "About me"]
