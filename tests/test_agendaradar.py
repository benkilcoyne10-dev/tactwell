"""Board agenda radar: agenda items that touch the user's issues, from the agenda's own words (no model call)."""
from __future__ import annotations

from basil.cos.agendaradar import AgendaRadar, flag, register_agenda_radar_tools, split_items

AGENDA = """SPRINGFIELD SCHOOL DISTRICT BOARD OF EDUCATION
Regular Meeting, December 8, 2026
1. Call to Order
2. Pledge of Allegiance
3. Approval of the Agenda
4. Public Comment
5. Consent Agenda
5.1 Approval of Minutes of November 24, 2026
5.2 Personnel report: resignations and new hires
6. Action Items
6.1 2027-28 Budget assumptions and preliminary levy
6.2 Cell phone policy for middle schools
  Proposed revision to Policy 5136: phones off and away during the school day
6.3 Northside High chiller replacement bid
7. Adjournment
"""


def test_items_are_split_with_their_detail_lines() -> None:
    items = split_items(AGENDA)
    assert items[0] == {"n": "1", "title": "Call to Order", "detail": ""}
    phone = next(i for i in items if i["n"] == "6.2")
    assert phone["title"] == "Cell phone policy for middle schools" and "Policy 5136" in phone["detail"]
    assert len(items) == 12


def test_flags_his_issues_and_what_voters_raised_most_talked_first() -> None:
    out = flag(AGENDA, mine=["phones & screens"], raised={"budget & taxes": 5, "class size": 2})
    assert [f["n"] for f in out["flagged"]] == ["6.1", "6.2"]  # 5 conversations outrank one named issue (3)
    assert out["flagged"][0]["why"] == "budget & taxes (5 voter conversations)"
    assert out["flagged"][1]["why"] == "phones & screens (your issue)"
    assert out["routine_items"] == 6  # call to order, pledge, agenda, consent agenda, minutes, adjournment
    assert out["line"].startswith("2 agenda items touch your issues; first: 6.1 2027-28 Budget")


def test_nothing_flagged_without_issues_and_says_so() -> None:
    out = flag(AGENDA)
    assert out["flagged"] == [] and "Nothing on this agenda" in out["line"]


class FakeTalks:
    def brief(self):  # type: ignore[no-untyped-def]
        return {"issues": [{"issue": "facilities", "count": 3}, {"issue": "safety", "count": 0}]}


class FakeDigests:
    def list(self, limit: int = 20):  # type: ignore[no-untyped-def]
        return [{"kind": "minutes", "meeting": "2026-11-24", "digest": {"items": []}},
                {"kind": "agenda", "meeting": "2026-12-08", "digest": {"items": [
                    {"what": "Award the Northside High chiller replacement bid", "why_it_matters": "$1.2M of building "
                     "maintenance money", "topics": ["facilities"]}]}}]


async def test_radar_scans_the_newest_saved_agenda_and_saves_his_issues(db) -> None:  # type: ignore[no-untyped-def]
    from basil.skills.registry import ToolRegistry

    radar = AgendaRadar(db, FakeTalks(), FakeDigests())
    out = radar.scan()
    assert out["meeting"] == "2026-12-08" and out["flagged"][0]["issues"] == ["facilities"]
    assert "3 voter conversations" in out["flagged"][0]["why"]
    registry = ToolRegistry()
    register_agenda_radar_tools(registry, radar)
    tool = registry.get("agenda_radar")
    assert (await tool.handler({"my_issues": ["phones", "class sizes"]}, None)) == {
        "my_issues": ["phones & screens", "class size"]}
    pasted = await tool.handler({"text": AGENDA}, None)
    assert "6.2" in [f["n"] for f in pasted["flagged"]]
    empty = AgendaRadar(db).scan()
    assert empty["flagged"] == [] and "BoardBook" in empty["line"]


# --------------------------------------------------------------------- watching BoardBook (recorded page shapes)
def _row(mid: str, when: str, title: str) -> str:  # one meeting row, as BoardBook's public page draws it (Nov 2026)
    return f"""<tr class=" row-for-board">
        <td>
            <div>
                {when} - {title}
            </div>
            <div class="margin-top-10"><b class="important-page-text">Meeting Type:</b>
Regular            </div>
        </td>
        <td><div><span id='location10627-{mid}-description'>Nicholson Board Room</span></div></td>
        <td class="nowrap"><ul class="list-unstyled">
            <li><a href="/Public/Agenda/0000?meeting={mid}">Agenda</a></li>
            <li><a href="/Public/Projector/1360?meeting={mid}">Projector</a></li>
        </ul></td>
    </tr>"""


ORG_PAGE = ("<html><table><tr><th>Meeting</th></tr>" + _row("780001", "December 1, 2026 at 5:30 PM",
            "Regular Board Meeting") + _row("778459", "November 23, 2026 at 5:00 PM",
            "Committee of the Whole Meeting") + "</table></html>")


def _item(aid: str, text: str, parent: str = "0") -> str:
    return f"""<tr class="agenda-item-information agenda-item-children-of-{parent}" data-agendaitemid="{aid}">
        <td class="agenda-item-checkbox-cell "><div style="padding-left: 0em"><div class="form-check">
            <i class="displayNone showOnDragAndDropStart fa fa-arrows-v"></i>
{text}
        </div><div id="attachments-for-{aid}"></div></div></td></tr>"""


AGENDA_PAGE = ("<h1 id=\"MeetingHeader\">December 1, 2026 at 5:30 PM - Regular Board Meeting</h1><table>"
               + _item("1", "I. CALL TO ORDER") + _item("2", "II. ACTION ITEMS")
               + _item("3", "II.A. Cell phone policy for middle schools &amp; high schools", "2")
               + _item("4", "II.B. Northside High chiller replacement bid (building maintenance)", "2") + _item("5", "III. ADJOURN") + "</table>")


class Clock:
    def __init__(self, now):  # type: ignore[no-untyped-def]
        self._now = now

    def now(self):  # type: ignore[no-untyped-def]
        return self._now


def test_boardbook_pages_parse_into_meetings_and_numbered_items() -> None:
    from basil.cos.agendaradar import parse_agenda, parse_meetings

    meetings = parse_meetings(ORG_PAGE)
    assert meetings[0] == {"id": "780001", "when": "2026-12-01T17:30", "title": "Regular Board Meeting",
                           "url": "https://meetings.boardbook.org/Public/Agenda/0000?meeting=780001"}
    assert len(meetings) == 2
    text = parse_agenda(AGENDA_PAGE)
    assert text.splitlines()[2] == "II.A. Cell phone policy for middle schools & high schools"
    items = split_items(text)
    assert [i["n"] for i in items] == ["I", "II", "II.A", "II.B", "III"]
    assert parse_meetings("<html>maintenance</html>") == [] and parse_agenda("") == ""


async def test_check_reads_only_upcoming_agendas_once_and_heads_up_the_day_before(db) -> None:  # type: ignore[no-untyped-def]
    from datetime import datetime

    fetched: list[str] = []

    async def fetch(url: str) -> str:
        fetched.append(url)
        return ORG_PAGE if url.endswith("/Organization/0000") else AGENDA_PAGE

    clock = Clock(datetime(2026, 11, 30, 9, 0))
    radar = AgendaRadar(db, FakeTalks(), None, clock, fetch=fetch)
    radar.set_issues(["phones"])
    out = await radar.check()
    assert fetched == ["https://meetings.boardbook.org/Public/Organization/0000",
                       "https://meetings.boardbook.org/Public/Agenda/0000?meeting=780001"]  # the past meeting isn't read
    m = out["meetings"][0]
    assert m["title"] == "Regular Board Meeting" and [f["n"] for f in m["flagged"]] == ["II.A", "II.B"]  # tie (his issue = 3 talks): agenda order
    await radar.check()
    assert len(fetched) == 3  # the list again, but an agenda already read isn't fetched twice
    hu = radar.heads_up()
    assert len(hu) == 1 and hu[0]["text"].startswith("School board tomorrow 5:30 PM (Regular Board Meeting): 2 agenda items")
    assert hu[0]["url"].endswith("meeting=780001") and hu[0]["key"] == "agenda:780001"
    assert radar.scan()["meeting"].startswith("Regular Board Meeting")  # the fetched agenda beats an old digest
    clock._now = datetime(2026, 11, 28, 9, 0)
    assert radar.heads_up() == []  # three days out: nothing yet
    clock._now = datetime(2026, 12, 2, 9, 0)
    assert radar.heads_up() == [] and radar.upcoming()["meetings"] == []  # it has passed


async def test_a_quiet_agenda_says_nothing_and_a_failed_read_is_kept_as_an_error(db) -> None:  # type: ignore[no-untyped-def]
    from datetime import datetime

    from basil.skills.registry import ToolRegistry

    async def down(url: str) -> str:
        raise RuntimeError("HTTP 503")

    radar = AgendaRadar(db, None, None, Clock(datetime(2026, 11, 30, 9, 0)), fetch=down)
    out = await radar.check()
    assert out["meetings"] == [] and "HTTP 503" in out["errors"]["meeting list"]

    async def fine(url: str) -> str:
        return ORG_PAGE if "Organization" in url else AGENDA_PAGE

    radar.fetch = fine
    await radar.check()
    assert radar.heads_up() == []  # no issues named, no voter talks: nothing touches anything, so no line
    registry = ToolRegistry()
    register_agenda_radar_tools(registry, radar)
    listed = await registry.get("agenda_radar").handler({"upcoming": True}, None)
    assert listed["meetings"][0]["flagged"] == [] and "Nothing on this agenda" in listed["meetings"][0]["line"]
