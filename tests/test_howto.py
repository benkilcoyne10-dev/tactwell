"""How the user does things: client steps learned from finished tasks, never from a single case."""
from __future__ import annotations

from basil.cos.crm import ClientCRM, register_crm_tools
from basil.cos.howto import procedure, register_howto_tools, routines
from basil.skills.registry import ToolContext, ToolRegistry

CLIENTS = [{"name": "Ann Lee", "stage": "paying"}, {"name": "Bo Park", "stage": "paying"},
           {"name": "Cal Dunn", "stage": "trial"}, {"name": "Will Hart", "stage": "lead"}]


def test_steps_repeat_across_clients_in_the_usual_order() -> None:
    out = procedure([
        "Send intake form to Ann Lee", "Book first session with Ann", "Buy Ann a water bottle",
        "Send intake form to Bo.", "Book first session with Bo Park", "Invoice Bo",
        "Send intake form to Cal", "I will call the bank", "Intro Ann to Bo",
    ], CLIENTS)
    assert [(s["step"], s["clients"]) for s in out["steps"]] == [
        ("Send intake form to {client}", 3), ("Book first session with {client}", 2)]
    assert out["next"] == [{"client": "Cal Dunn", "next": "Book first session with Cal Dunn", "done": 1, "of": 2}]
    assert out["say"].startswith("For a client you usually: Send intake form to them;")


def test_one_client_is_not_a_procedure_and_closed_clients_get_no_next_step() -> None:
    one = procedure(["Send intake form to Ann"], CLIENTS)
    assert one["steps"] == [] and one["next"] == [] and "Nothing repeats yet" in one["say"]
    closed = [*CLIENTS[:2], {"name": "Cal Dunn", "stage": "lost"}]
    out = procedure(["Call Ann", "Bill Ann", "Call Bo", "Bill Bo", "Call Cal"], closed)
    assert len(out["steps"]) == 2 and out["next"] == []


async def test_tool_reads_the_real_tables_for_owner_only(db, clock) -> None:  # type: ignore[no-untyped-def]
    crm = ClientCRM(db, clock)
    for name in ("Ann Lee", "Bo Park"):
        crm.add(name, "paying")
        db.execute("INSERT INTO tasks(title, state, created_at, updated_at, done_at) VALUES(?, 'done', 1, 1, 1)",
                   (f"Send intake form to {name}",))
    registry = ToolRegistry()
    register_howto_tools(registry, db)
    tool = registry.get("how_you_do_things")
    assert "error" in await tool.handler({}, ToolContext(source="mcp"))
    out = await tool.handler({}, ToolContext(source="user"))
    assert out["steps"] == [{"step": "Send intake form to {client}", "clients": 2}] and out["routines"] == []


def test_a_routine_outside_coaching_needs_two_occasions_close_together() -> None:
    day = 86400.0
    rows = [{"title": t, "done_at": d * day} for t, d in (
        ("File the 2025 annual report", 0), ("Save the receipt", 1), ("Mow the lawn", 20),
        ("Send intake form to Ann Lee", 364),  # a client's task never enters a routine
        ("File the 2026 annual report", 365), ("Save the receipt", 365.5),
        ("Mow the lawn", 400), ("Wash the truck", 420), ("Mow the lawn", 440), ("Wash the truck", 460))]
    assert routines(rows, CLIENTS) == [{"after": "File the 2026 annual report", "then": "Save the receipt", "times": 2}]


async def test_a_new_client_comes_with_the_usual_first_step(db, clock) -> None:  # type: ignore[no-untyped-def]
    crm = ClientCRM(db, clock)
    registry = ToolRegistry()
    register_crm_tools(registry, crm)
    add = registry.get("client_add").handler
    assert "usual_first_step" not in await add({"name": "Ann Lee"}, ToolContext(source="user"))  # nothing repeats yet
    await add({"name": "Bo Park"}, ToolContext(source="user"))
    for name in ("Ann Lee", "Bo Park"):
        db.execute("INSERT INTO tasks(title, state, created_at, updated_at, done_at) VALUES(?, 'done', 1, 1, 1)",
                   (f"Send intake form to {name}",))
    out = await add({"name": "Cal Dunn"}, ToolContext(source="user"))
    assert out["usual_first_step"] == "Send intake form to Cal Dunn" and "only if the user says yes" in out["note"]
    assert db.query("SELECT COUNT(*) AS n FROM tasks")[0]["n"] == 2  # offered, never added
