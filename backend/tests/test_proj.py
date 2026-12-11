"""Projects: teams, timesheets and their rules, cost rates from salaries, billing through GST
invoices, milestones, expenses, budgets, privacy of costs and the project watch agent."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal as D

import pytest
from sqlalchemy import select

from helmos.agents import Trigger, run_agent
from helmos.kernel import commands as bus
from helmos.kernel.errors import Forbidden, InvalidInput, InvalidState
from helmos.kernel.models import InboxItem, Membership, User
from helmos.modules.ledger import service as gl
from helmos.modules.o2c.models import SalesInvoice
from helmos.modules.proj import queries as PQ
from helmos.modules.proj import service as ps
from helmos.modules.proj.models import TimeEntry

from .conftest import gstin

TODAY = date(2026, 7, 10)


def ctx(company, who="admin", today=TODAY):  # type: ignore[no-untyped-def]
    c = company.ctx(who)
    c.now = datetime(today.year, today.month, today.day, 9, 30, tzinfo=UTC)
    return c


def run(company, who, name, payload, today=TODAY, **kw):  # type: ignore[no-untyped-def]
    return bus.execute(ctx(company, who, today), name, payload, **kw)


def do(company, who, name, payload, today=TODAY, **kw):  # type: ignore[no-untyped-def]
    out = run(company, who, name, payload, today, **kw)
    assert out.status == "done", out
    return out.result


def fh2(company) -> bus.Approval:  # type: ignore[no-untyped-def]
    return bus.Approval(str(company.users["finance_head_2"]), "Second Finance", ["finance_head"])


def bal(company, code: str) -> D:  # type: ignore[no-untyped-def]
    return gl.balances(ctx(company), codes=[code]).get(code, D("0"))


def email(company, role: str) -> str:  # type: ignore[no-untyped-def]
    return company.session.get(User, company.users[role]).email


@pytest.fixture
def studio(make_company):  # type: ignore[no-untyped-def]
    """A services company. Eidaan (the sales exec's login) and Mansi (the sales manager's)
    are on staff; one client and one service item."""
    c = make_company("services")
    m = c.session.execute(select(Membership).where(Membership.user_id == c.users["sales_manager"])).scalar_one()
    m.roles = [*m.roles, "project_manager"]
    c.session.flush()
    for code, name, role, sal in (
        ("E1", "Eidaan", "sales_exec", {"basic": "30000", "hra": "12000", "special": "8000"}),
        ("E2", "Mansi", "sales_manager", {"basic": "9000", "hra": "4000", "special": "3000"}),
    ):
        do(
            c,
            "admin",
            "hr.create_employee",
            {"code": code, "name": name, "email": email(c, role), "join_date": "2026-04-01", "salary": sal},
        )
    cust = do(c, "admin", "o2c.create_customer", {"name": "Harbour Lights LLP", "gstin": gstin("27")})
    do(
        c,
        "admin",
        "o2c.create_item",
        {"sku": "SVC-CONSULT", "name": "Consulting", "hsn": "998311", "uom": "HRS", "rate": "2000", "gst_rate": "18"},
    )
    c.customer = cust["number"]  # type: ignore[attr-defined]
    return c


def tm_project(c, **kw):  # type: ignore[no-untyped-def]
    payload = {
        "code": "P1",
        "name": "Website rebuild",
        "customer": c.customer,
        "billing": "time_material",
        "start_date": "2026-06-01",
        "manager": "E2",
        "item": "SVC-CONSULT",
        "budget_hours": "20",
        "budget_cost": "10000",
        "members": [{"employee": "E1", "bill_rate": "2000"}, {"employee": "E2", "bill_rate": "3000"}],
        **kw,
    }
    return do(c, "admin", "proj.create_project", payload)


def log(c, who, date_, hours, **kw):  # type: ignore[no-untyped-def]
    return do(c, who, "proj.log_time", {"code": "P1", "date": date_, "hours": hours, **kw})


def test_time_rules_cost_rates_and_billing(studio):
    c = studio
    tm_project(c)
    a = log(c, "sales_exec", "2026-06-10", "6", task="Design review")
    b = log(c, "sales_exec", "2026-06-11", "2.5")
    m = log(c, "sales_manager", "2026-06-12", "4")
    assert (a["employee"], a["billable"], a["status"]) == ("E1", True, "submitted")

    with pytest.raises(InvalidInput, match="more than 16"):
        log(c, "sales_exec", "2026-06-10", "11")
    with pytest.raises(InvalidInput, match="future"):
        log(c, "sales_exec", "2026-07-11", "1")
    with pytest.raises(InvalidInput, match="starts on"):
        log(c, "sales_exec", "2026-05-29", "1")
    with pytest.raises(Forbidden, match="someone else"):
        log(c, "sales_exec", "2026-06-12", "1", employee="E2")
    with pytest.raises(Forbidden):
        do(c, "sales_exec", "proj.decide_time", {"entry_ids": [a["id"]], "approve": True})
    with pytest.raises(Forbidden, match="someone else approves your time"):
        do(c, "sales_manager", "proj.decide_time", {"entry_ids": [m["id"]], "approve": True})

    do(c, "sales_manager", "proj.decide_time", {"entry_ids": [a["id"], b["id"]], "approve": True})
    do(c, "admin", "proj.decide_time", {"entry_ids": [m["id"]], "approve": True})

    # Cost per hour: salary plus employer PF and ESI over 8 hours x 22 days.
    p = ps.project(ctx(c), "P1")
    e1 = ps.cost_rate(ctx(c), ps.hs.employee(ctx(c), "E1"), date(2026, 6, 10))
    e2 = ps.cost_rate(ctx(c), ps.hs.employee(ctx(c), "E2"), date(2026, 6, 12))
    assert (e1, e2) == (D("295.17"), D("100.51"))  # 51,950 / 176 and 17,690 / 176
    t = ps.totals(ctx(c), p)
    assert (t.hours, t.billable_hours, t.unbilled) == (D("12.5"), D("12.5"), D("29000.00"))
    assert t.labour_cost == D("1771.02") + D("737.93") + D("402.04")

    inv = do(c, "accountant", "proj.create_invoice", {"code": "P1"})
    assert inv["status"] == "draft" and inv["before_gst"] == "29000.00"
    assert inv["grand_total"] == "34220"  # 18% GST, intra-state
    with pytest.raises(InvalidState, match="nothing"):
        do(c, "accountant", "proj.create_invoice", {"code": "P1"})
    do(c, "accountant", "o2c.submit_invoice", {"invoice_id": inv["id"]})
    assert bal(c, "4100") == D("-29000.00")
    t = ps.totals(ctx(c), p)
    assert (t.billed, t.unbilled) == (D("29000.00"), D("0"))

    # Cancelling the invoice frees the hours to bill again.
    do(c, "accountant", "o2c.cancel_invoice", {"invoice_id": inv["id"], "reason": "wrong rate"}, approvals=[fh2(c)])
    assert ps.totals(ctx(c), p).unbilled == D("29000.00")
    again = do(c, "accountant", "proj.create_invoice", {"code": "P1", "upto": "2026-06-11"})
    assert again["hours"] == "8.50" and again["before_gst"] == "17000.00"
    lines = c.session.get(SalesInvoice, uuid.UUID(again["id"])).lines
    assert [ln.description for ln in lines] == ["Website rebuild: Eidaan, 8.5 hours, 10 Jun to 11 Jun 2026"]


def test_expenses_budgets_write_offs_and_status(studio):
    c = studio
    tm_project(c)
    x = do(c, "accountant", "proj.record_expense", {"code": "P1", "description": "Font licence", "amount": "3000"})
    assert x["number"].startswith("PEX/26-27/")
    assert bal(c, "6700") == D("3000") and bal(c, "1200") == D("-3000")

    out = run(c, "admin", "proj.set_budget", {"code": "P1", "budget_hours": "30", "reason": "phase two"})
    assert out.status == "pending_approval" and out.rules == ["project_budget_increase"]
    do(c, "admin", "proj.set_budget", {"code": "P1", "budget_hours": "22", "reason": "small change"})

    e = [log(c, "sales_exec", f"2026-06-{d:02d}", "8") for d in (15, 16)]
    do(c, "sales_manager", "proj.decide_time", {"entry_ids": [r["id"] for r in e], "approve": True})
    out = run(c, "admin", "proj.write_off_time", {"entry_ids": [r["id"] for r in e], "reason": "rework"})
    assert out.status == "pending_approval" and out.rules == ["write_off_time"]  # 32,000 of time
    do(c, "admin", "proj.write_off_time", {"entry_ids": [e[0]["id"]], "reason": "rework"})
    t = ps.totals(ctx(c), ps.project(ctx(c), "P1"))
    assert (t.written_off_hours, t.unbilled) == (D("8"), D("16000.00") + D("3000"))

    with pytest.raises(InvalidState, match="not billed yet"):
        do(c, "admin", "proj.set_status", {"code": "P1", "status": "completed"})
    do(c, "accountant", "proj.create_invoice", {"code": "P1"})
    do(c, "admin", "proj.set_status", {"code": "P1", "status": "completed"})
    with pytest.raises(InvalidState, match="completed"):
        log(c, "sales_exec", "2026-06-17", "1")

    do(
        c,
        "admin",
        "proj.create_project",
        {
            "code": "INT",
            "name": "Hiring drive",
            "billing": "internal",
            "start_date": "2026-06-01",
            "members": [{"employee": "E1"}],
        },
    )
    with pytest.raises(InvalidInput, match="internal"):
        do(c, "sales_exec", "proj.log_time", {"code": "INT", "date": "2026-06-20", "hours": "2", "billable": True})
    r = do(c, "sales_exec", "proj.log_time", {"code": "INT", "date": "2026-06-20", "hours": "2"})
    assert r["billable"] is False


def test_fixed_price_milestones(studio):
    c = studio
    with pytest.raises(InvalidInput, match="more than the contract"):
        tm_project(c, billing="fixed", contract_value="100000", milestones=[{"name": "Design", "amount": "120000"}])
    p = tm_project(
        c,
        billing="fixed",
        contract_value="100000",
        milestones=[
            {"name": "Design", "due_date": "2026-06-30", "amount": "40000"},
            {"name": "Launch", "amount": "50000"},
        ],
    )
    assert "note" in p  # 90,000 of 100,000 covered
    d = PQ.project_detail(ctx(c), "P1", pay=False)
    design = d["milestones"][0]
    assert design["late"] is True
    do(c, "admin", "proj.complete_milestone", {"milestone_id": design["id"]})
    inv = do(c, "accountant", "proj.create_invoice", {"code": "P1"})
    assert inv["milestones"] == 1 and inv["before_gst"] == "40000.00"
    with pytest.raises(InvalidState, match="billed"):
        do(c, "admin", "proj.set_status", {"code": "P1", "status": "cancelled"})
    with pytest.raises(InvalidState, match="milestones still open"):
        do(c, "admin", "proj.set_status", {"code": "P1", "status": "completed"})
    out = run(c, "admin", "proj.set_budget", {"code": "P1", "contract_value": "130000", "reason": "scope"})
    assert out.status == "pending_approval"
    d = PQ.project_detail(ctx(c), "P1", pay=False)
    assert d["contract_left"] == D("60000") and "margin" not in d and "cost_rate" not in d["members"][0]
    assert "margin" in PQ.project_detail(ctx(c), "P1", pay=True)


def test_project_watch(studio):
    c = studio
    tm_project(c, end_date="2026-07-05", milestones=[{"name": "Kick-off", "due_date": "2026-06-05"}])
    e = [log(c, "sales_exec", f"2026-06-{d:02d}", "8") for d in (1, 2, 3)]
    do(c, "sales_manager", "proj.decide_time", {"entry_ids": [r["id"] for r in e], "approve": True})
    w = log(c, "sales_exec", "2026-06-04", "1")  # still waiting, logged a month ago
    c.session.get(TimeEntry, uuid.UUID(w["id"])).created_at = datetime(2026, 6, 4, 18, 0, tzinfo=UTC)
    c.session.flush()

    res = run_agent(ctx(c, "admin", date(2026, 7, 10)), "project_watch", Trigger("schedule"))
    assert any(d["decision"] == "executed" for d in res.decisions)
    p = ps.project(ctx(c), "P1")
    assert ps.totals(ctx(c), p).unbilled == 0  # the 24 approved hours are on a draft invoice
    titles = [
        i.title for i in c.session.execute(select(InboxItem).where(InboxItem.source == "project_watch")).scalars()
    ]
    for want in (
        "P1 has used 120.0% of its budget hours",
        "Approve 1 hour on P1",
        "Nobody has logged time on P1 for 36 days",
        "P1 milestone Kick-off is late",
        "P1 is past its end date",
    ):
        assert want in titles, titles
    # A second run raises nothing new.
    res = run_agent(ctx(c, "admin", date(2026, 7, 10)), "project_watch", Trigger("schedule"))
    assert not [d for d in res.decisions if d["decision"] in ("executed", "flagged")]


def test_costs_are_pay_data_over_the_api(studio):
    from fastapi.testclient import TestClient

    from helmos.api.app import create_app

    from .conftest import PASSWORD

    c = studio
    tm_project(c)
    e = log(c, "sales_exec", "2026-06-10", "6")
    do(c, "sales_manager", "proj.decide_time", {"entry_ids": [e["id"]], "approve": True})
    c.session.commit()
    client = TestClient(create_app())

    def login(role: str) -> dict[str, str]:
        tok = client.post("/api/auth/login", json={"email": email(c, role), "password": PASSWORD}).json()["token"]
        return {"Authorization": f"Bearer {tok}"}

    viewer, fin = login("viewer"), login("finance_head")
    rows = client.get("/api/proj/projects", headers=viewer).json()
    assert rows[0]["hours"] == "6.00" and "cost" not in rows[0] and "margin" not in rows[0]
    d = client.get("/api/proj/projects/P1", headers=viewer).json()
    assert "cost" not in d["time"][0] and "cost_rate" not in d["members"][0]
    d = client.get("/api/proj/projects/P1", headers=fin).json()
    assert d["labour_cost"] == "1771.02" and d["time"][0]["cost_rate"] == "295.17"
    assert client.get("/api/proj/time?status=approved", headers=fin).json()[0]["cost"] == "1771.02"
