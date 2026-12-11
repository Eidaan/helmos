"""HR and payroll: employees, leave, the payroll arithmetic, postings, statutory dues, pay privacy
and the payroll prep agent."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal as D

import pytest
from sqlalchemy import select

from helmos.agents import Trigger, run_agent
from helmos.kernel import commands as bus
from helmos.kernel.context import permits
from helmos.kernel.errors import Forbidden, InvalidInput, InvalidState
from helmos.kernel.models import InboxItem
from helmos.modules.hr import queries as HQ
from helmos.modules.hr import service as hs
from helmos.modules.ledger import service as gl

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


def hire(company, code, name, basic, hra="0", special="0", **kw):  # type: ignore[no-untyped-def]
    payload = {
        "code": code,
        "name": name,
        "join_date": kw.pop("join_date", "2026-04-01"),
        "salary": {"basic": basic, "hra": hra, "special": special},
        **kw,
    }
    return do(company, "admin", "hr.create_employee", payload)


@pytest.fixture
def staff(make_company):  # type: ignore[no-untyped-def]
    """Eidaan in Maharashtra above the PF ceiling and ESI limit; Mansi in Karnataka under both."""
    c = make_company("trading")
    hire(c, "E1", "Eidaan", "30000", "12000", "8000", department="Finance", pan="ABCDE1234F")
    hire(c, "E2", "Mansi", "9000", "4000", "3000", state_code="29", gender="female", department="Sales")
    return c


def line(run_detail, code):  # type: ignore[no-untyped-def]
    return next(ln for ln in run_detail["lines"] if ln["employee"]["code"] == code)


def test_payroll_arithmetic_and_postings(staff):
    r = do(staff, "admin", "hr.create_payroll_run", {"period": "2026-06-15"})
    assert r["status"] == "draft" and r["people"] == 2 and r["skipped"] == []
    d = HQ.run_detail(ctx(staff), bus_uuid(r["id"]))
    e1, e2 = line(d, "E1"), line(d, "E2")

    # Eidaan: PF on the 15,000 ceiling, no ESI above 21,000, Maharashtra PT 200, no tax under the rebate.
    assert (e1["gross"], e1["pf_wage"], e1["pf_employee"]) == (D("50000"), D("15000"), D("1800"))
    assert (e1["pf_employer_eps"], e1["pf_employer_epf"], e1["pf_admin"]) == (D("1250"), D("550"), D("150"))
    assert (e1["esi_employee"], e1["esi_employer"], e1["pt"], e1["tds"]) == (D("0"), D("0"), D("200"), D("0"))
    assert e1["net"] == D("48000")
    # Mansi: PF on full basic, ESI on gross, no PT under Karnataka's threshold.
    assert (e2["gross"], e2["pf_employee"], e2["pf_employer_eps"], e2["pf_employer_epf"]) == (
        D("16000"),
        D("1080"),
        D("750"),
        D("330"),
    )
    assert (e2["esi_employee"], e2["esi_employer"], e2["pt"], e2["net"]) == (D("120"), D("520"), D("0"), D("14800"))

    sub = do(staff, "admin", "hr.submit_payroll_run", {"run_id": r["id"]})
    assert sub["status"] == "submitted" and sub["pay_by"] == "2026-07-07"
    assert bal(staff, "6200") == D("66000")
    assert bal(staff, "6210") == D("1250") + D("550") + D("150") + D("750") + D("330") + D("90") + D("520")
    assert bal(staff, "2400") == D("-62800")
    assert bal(staff, "2410") == -(D("1800") + D("1950") + D("1080") + D("1170"))
    assert bal(staff, "2420") == D("-640")
    assert bal(staff, "2430") == D("-200")
    assert HQ.payroll_check(ctx(staff))["ok"]

    out = run(staff, "admin", "hr.pay_payroll_run", {"run_id": r["id"]})
    assert out.status == "pending_approval" and out.rules == ["pay_salaries"]
    paid = do(staff, "admin", "hr.pay_payroll_run", {"run_id": r["id"]}, approvals=[fh2(staff)])
    assert paid["status"] == "paid" and bal(staff, "2400") == 0
    assert HQ.payroll_check(ctx(staff))["ok"]
    with pytest.raises(InvalidState, match="paid"):
        do(staff, "admin", "hr.cancel_payroll_run", {"run_id": r["id"], "reason": "oops"})


def bus_uuid(s: str):  # type: ignore[no-untyped-def]
    import uuid

    return uuid.UUID(s)


def test_tax_projection_rebate_and_marginal_relief(staff):
    cfg = ctx(staff).config.hr
    assert hs.tax_on(cfg, D("1200000")) == 0
    # 12.1 lakh: slab tax is 61,500 but relief caps it at the 10,000 over the rebate line, plus cess.
    assert hs.tax_on(cfg, D("1210000")) == D("10400")
    assert hs.tax_on(cfg, D("1725000")) == D("150800")

    hire(staff, "E3", "Arjun", "80000", "40000", "30000", pan="ABCDE1235F")
    r = do(staff, "admin", "hr.create_payroll_run", {"period": "2026-04-01"})
    e3 = line(HQ.run_detail(ctx(staff), bus_uuid(r["id"])), "E3")
    # 18 lakh a year less the 75,000 standard deduction: 1,50,800 of tax over 12 months.
    assert e3["tds"] == D("12567")
    do(staff, "admin", "hr.submit_payroll_run", {"run_id": r["id"]})
    may = do(staff, "admin", "hr.create_payroll_run", {"period": "2026-05-01"})
    e3 = line(HQ.run_detail(ctx(staff), bus_uuid(may["id"])), "E3")
    assert e3["tds"] == D("12567")  # (1,50,800 - 12,567) / 11 months


def test_professional_tax_slabs():
    from helmos.kernel.settings import validated

    cfg = validated("trading", {}).hr
    feb, jun = date(2027, 2, 1), date(2026, 6, 1)
    assert hs.pt_amount(cfg, "27", None, D("9000"), jun) == 175
    assert hs.pt_amount(cfg, "27", None, D("50000"), feb) == 300
    assert hs.pt_amount(cfg, "27", "female", D("20000"), jun) == 0
    assert hs.pt_amount(cfg, "36", None, D("18000"), jun) == 150
    assert hs.pt_amount(cfg, "07", None, D("90000"), jun) == 0  # no slabs configured


def test_proration_and_unpaid_leave(staff):
    hire(staff, "E3", "Neha", "20000", "5000", join_date="2026-06-16", esi_member=False)
    lv = do(
        staff,
        "admin",
        "hr.request_leave",
        {"code": "E1", "kind": "unpaid", "from_date": "2026-06-10", "to_date": "2026-06-11"},
    )
    do(staff, "finance_head", "hr.decide_leave", {"leave_id": lv["id"], "approve": True})
    r = do(staff, "admin", "hr.create_payroll_run", {"period": "2026-06-01"})
    d = HQ.run_detail(ctx(staff), bus_uuid(r["id"]))
    e1, e3 = line(d, "E1"), line(d, "E3")
    assert (e1["payable_days"], e1["lop_days"]) == (D("28"), D("2"))
    assert (e1["basic"], e1["hra"], e1["special"], e1["gross"]) == (D("28000"), D("11200"), D("7467"), D("46667"))
    assert e1["pf_wage"] == D("15000")
    assert (e3["payable_days"], e3["gross"], e3["pf_wage"]) == (D("15"), D("12500"), D("10000"))
    assert "days outside employment" in e3["notes"]


def test_leave_rules(staff):
    e1 = hs.employee(ctx(staff), "E1")
    b = hs.leave_balance(ctx(staff), e1, "casual", date(2026, 7, 1))
    assert b["entitled"] == D("6") and b["left"] == D("6")
    lv = do(
        staff,
        "admin",
        "hr.request_leave",
        {"code": "E1", "kind": "casual", "from_date": "2026-07-13", "to_date": "2026-07-17"},
    )
    with pytest.raises(InvalidState, match="already has casual leave"):
        do(
            staff,
            "admin",
            "hr.request_leave",
            {"code": "E1", "kind": "sick", "from_date": "2026-07-15", "to_date": "2026-07-15"},
        )
    with pytest.raises(InvalidState, match="1 days of casual leave left"):
        do(
            staff,
            "admin",
            "hr.request_leave",
            {"code": "E1", "kind": "casual", "from_date": "2026-08-03", "to_date": "2026-08-04"},
        )
    half = do(
        staff,
        "admin",
        "hr.request_leave",
        {"code": "E1", "kind": "casual", "from_date": "2026-08-03", "to_date": "2026-08-03", "half_day": True},
    )
    assert D(half["days"]) == D("0.5")
    with pytest.raises(InvalidInput, match="unknown leave kind"):
        do(
            staff,
            "admin",
            "hr.request_leave",
            {"code": "E1", "kind": "sabbatical", "from_date": "2026-09-01", "to_date": "2026-09-01"},
        )
    do(staff, "finance_head", "hr.decide_leave", {"leave_id": lv["id"], "approve": False, "note": "audit week"})
    assert hs.leave_balance(ctx(staff), e1, "casual", date(2026, 7, 1))["pending"] == D("0.5")

    # Unpaid leave cannot change a month whose payroll is posted.
    r = do(staff, "admin", "hr.create_payroll_run", {"period": "2026-06-01"})
    do(staff, "admin", "hr.submit_payroll_run", {"run_id": r["id"]})
    late = do(
        staff,
        "admin",
        "hr.request_leave",
        {"code": "E2", "kind": "unpaid", "from_date": "2026-06-29", "to_date": "2026-06-30"},
    )
    with pytest.raises(InvalidState, match="posted"):
        do(staff, "finance_head", "hr.decide_leave", {"leave_id": late["id"], "approve": True})


def test_controls_and_approvals(staff):
    r = do(staff, "admin", "hr.create_payroll_run", {"period": "2026-05-01"})
    do(staff, "admin", "hr.submit_payroll_run", {"run_id": r["id"]})
    with pytest.raises(InvalidState, match="posted through May 2026"):
        do(
            staff,
            "admin",
            "hr.set_salary",
            {"code": "E2", "effective_from": "2026-05-01", "basic": "9500", "reason": "late raise"},
        )
    with pytest.raises(InvalidInput, match="first of a month"):
        do(
            staff,
            "admin",
            "hr.set_salary",
            {"code": "E2", "effective_from": "2026-06-10", "basic": "9500", "reason": "raise"},
        )
    # A 50% raise needs a finance head; with it, June's payroll moves more than 10% and needs one too.
    out = run(
        staff,
        "admin",
        "hr.set_salary",
        {
            "code": "E1",
            "effective_from": "2026-06-01",
            "basic": "45000",
            "hra": "18000",
            "special": "12000",
            "reason": "promotion",
        },
    )
    assert out.status == "pending_approval" and out.rules == ["salary_raise"]
    do(
        staff,
        "admin",
        "hr.set_salary",
        {
            "code": "E1",
            "effective_from": "2026-06-01",
            "basic": "45000",
            "hra": "18000",
            "special": "12000",
            "reason": "promotion",
        },
        approvals=[fh2(staff)],
    )
    jun = do(staff, "admin", "hr.create_payroll_run", {"period": "2026-06-01"})
    assert D(jun["change_pct"]) == D("37.9")
    assert run(staff, "admin", "hr.submit_payroll_run", {"run_id": jun["id"]}).rules == ["payroll_change"]

    # Payroll accounts are control accounts.
    with pytest.raises(InvalidInput, match="payroll"):
        do(
            staff,
            "accountant",
            "gl.post_journal",
            {
                "date": "2026-07-01",
                "memo": "Clear PF",
                "lines": [
                    {"account": "2410", "debit": "100", "credit": "0"},
                    {"account": "1200", "debit": "0", "credit": "100"},
                ],
            },
        )

    # Cancelling a posted, unpaid run reverses its entry.
    may_cost = bal(staff, "6200")
    do(staff, "admin", "hr.cancel_payroll_run", {"run_id": r["id"], "reason": "wrong month"})
    assert bal(staff, "6200") == may_cost - D("66000") and bal(staff, "2400") == 0

    do(staff, "admin", "hr.exit_employee", {"code": "E2", "exit_date": "2026-06-20", "reason": "moved city"})
    d = HQ.run_detail(ctx(staff), bus_uuid(do(staff, "admin", "hr.create_payroll_run", {"period": "2026-06-01"})["id"]))
    assert line(d, "E2")["payable_days"] == D("20")


def test_statutory_dues_and_payments(staff):
    r = do(staff, "admin", "hr.create_payroll_run", {"period": "2026-06-01"})
    do(staff, "admin", "hr.submit_payroll_run", {"run_id": r["id"]})
    dues = {x["kind"]: x for x in hs.dues(ctx(staff))}
    assert set(dues) == {"pf", "esi", "pt"}
    assert dues["pf"]["due"] == D("6000") and dues["pf"]["due_date"] == date(2026, 7, 15)
    assert dues["pt"]["due_date"] == date(2026, 7, 31) and dues["pf"]["status"] == "open"
    with pytest.raises(InvalidInput, match="only 640"):
        do(staff, "admin", "hr.pay_statutory", {"kind": "esi", "period": "2026-06-01", "amount": "700"})
    with pytest.raises(InvalidState, match="nothing is owed"):
        do(staff, "admin", "hr.pay_statutory", {"kind": "tds", "period": "2026-06-01", "amount": "10"})
    p = do(
        staff,
        "admin",
        "hr.pay_statutory",
        {"kind": "pf", "period": "2026-06-01", "amount": "6000", "reference": "ECR 1"},
    )
    assert D(p["left"]) == 0 and bal(staff, "2410") == 0
    late = {x["kind"]: x for x in hs.dues(ctx(staff, today=date(2026, 7, 20)))}
    assert late["pf"]["status"] == "paid" and late["esi"]["status"] == "overdue"
    assert HQ.payroll_check(ctx(staff))["ok"]
    with pytest.raises(InvalidState, match="already paid"):
        do(staff, "admin", "hr.cancel_payroll_run", {"run_id": r["id"], "reason": "redo"})


def test_pay_data_is_private(staff):
    for role in ("viewer", "accountant", "sales_exec"):
        perms = list(ctx(staff, role).actor.permissions)
        assert not permits(perms, "read:pay.salaries"), role
    assert permits(list(ctx(staff, "finance_head").actor.permissions), "read:pay.salaries")
    assert permits(["read:pay.*"], "read:pay.statutory")
    assert not permits(["read:*"], "read:pay.salaries")
    assert permits(["*"], "read:pay.salaries")
    assert permits(["read:*"], "read:hr.employees")
    with pytest.raises(Forbidden):
        do(
            staff,
            "viewer",
            "hr.set_salary",
            {"code": "E1", "effective_from": "2026-08-01", "basic": "1", "reason": "nope"},
        )
    rows = HQ.list_employees(ctx(staff, "viewer"), pay=False)
    assert all("monthly_gross" not in r for r in rows)
    d = HQ.employee_detail(ctx(staff), "E1", pay=False)
    assert d["pan"] == "••••••234F" and "salary_history" not in d


def test_payroll_prep_agent(staff):
    do(staff, "admin", "hr.create_employee", {"code": "E4", "name": "Vikram", "join_date": "2026-07-01"})
    lv = do(
        staff,
        "admin",
        "hr.request_leave",
        {"code": "E2", "kind": "sick", "from_date": "2026-07-27", "to_date": "2026-07-27"},
    )
    res = run_agent(ctx(staff, today=date(2026, 7, 26)), "payroll_prep", Trigger("schedule"))
    assert [d["decision"] for d in res.decisions].count("executed") == 2
    runs = HQ.list_runs(ctx(staff))
    assert {r["month"] for r in runs} == {"June 2026", "July 2026"} and all(r["status"] == "draft" for r in runs)
    flags = {
        i.title for i in staff.session.execute(select(InboxItem).where(InboxItem.source == "payroll_prep")).scalars()
    }
    assert "Set a salary for Vikram" in flags
    assert "Decide Mansi's sick leave" in flags
    # Second pass: nothing new to prepare; the June draft is past its pay day (7 July).
    again = run_agent(ctx(staff, today=date(2026, 7, 26)), "payroll_prep", Trigger("schedule"))
    assert [d["decision"] for d in again.decisions] == ["flagged"]
    assert "Check and submit June 2026 payroll" in {
        i.title for i in staff.session.execute(select(InboxItem).where(InboxItem.source == "payroll_prep")).scalars()
    }
    third = run_agent(ctx(staff, today=date(2026, 7, 26)), "payroll_prep", Trigger("schedule"))
    assert third.decisions == []
    assert lv["status"] == "requested"


def test_pay_data_over_the_api(staff):
    from fastapi.testclient import TestClient

    from helmos.api.app import create_app
    from helmos.kernel.models import User

    from .conftest import PASSWORD

    r = do(staff, "admin", "hr.create_payroll_run", {"period": "2026-06-01"})
    run_agent(ctx(staff), "payroll_prep", Trigger("schedule"))
    staff.session.commit()
    client = TestClient(create_app())

    def login(role: str) -> dict[str, str]:
        email = staff.session.get(User, staff.users[role]).email
        tok = client.post("/api/auth/login", json={"email": email, "password": PASSWORD}).json()["token"]
        return {"Authorization": f"Bearer {tok}"}

    viewer, fin = login("viewer"), login("finance_head")
    people = client.get("/api/hr/employees", headers=viewer).json()
    assert {p["code"] for p in people} == {"E1", "E2"} and all("monthly_gross" not in p for p in people)
    assert client.get("/api/hr/payroll-runs", headers=viewer).status_code == 403
    assert client.get(f"/api/hr/payroll-runs/{r['id']}", headers=viewer).status_code == 403
    assert client.get("/api/hr/statutory", headers=viewer).status_code == 403
    e1 = client.get("/api/hr/employees/E1", headers=viewer).json()
    assert "salary_history" not in e1 and all(a["payload"] == {"withheld": "pay data"} for a in e1["activity"])
    assert not [i for i in client.get("/api/inbox", headers=viewer).json() if i["source"] == "payroll_prep"]
    assert client.get("/api/agent-runs?agent=payroll_prep", headers=login("accountant")).json() == []

    assert client.get(f"/api/hr/payroll-runs/{r['id']}", headers=fin).json()["net"] == "62800.00"
    e1 = client.get("/api/hr/employees/E1", headers=fin).json()
    assert e1["monthly_gross"] == "50000.00" and e1["salary_history"][0]["basic"] == "30000.00"
    assert client.get("/api/hr/overview", headers=fin).json()["check"]["ok"] is True
