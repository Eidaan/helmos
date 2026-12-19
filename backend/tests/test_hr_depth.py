"""HR depth: pay charged to cost centres, salary advances recovered from payroll, and full and
final settlements with leave encashment, gratuity, notice recovery and the advance left."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal as D

import pytest

from helmos.kernel.errors import InvalidInput, InvalidState
from helmos.modules.hr import queries as HQ
from helmos.modules.hr import service as hs
from helmos.modules.ledger.models import JournalLine
from tests.test_hr import bal, ctx, do, fh2, hire, run

JUL = date(2026, 7, 10)
AUG = date(2026, 8, 10)


@pytest.fixture
def team(make_company):  # type: ignore[no-untyped-def]
    c = make_company("trading")
    hire(c, "E1", "Eidaan", "30000", "12000", "8000", department="Finance", cost_centre="ADMIN", pan="ABCDE1234F")
    hire(c, "E2", "Mansi", "9000", "4000", "3000", department="Sales", cost_centre="SALES", join_date="2019-06-01")
    return c


def test_payroll_lands_on_each_persons_cost_centre(team):  # type: ignore[no-untyped-def]
    with pytest.raises(InvalidInput, match="unknown cost centre"):
        do(team, "admin", "hr.update_employee", {"code": "E1", "cost_centre": "NOPE"})
    r = do(team, "admin", "hr.create_payroll_run", {"period": "2026-06-01"})
    d = HQ.run_detail(ctx(team), uuid.UUID(r["id"]))
    centres = {row["code"]: row for row in d["by_cost_centre"]}
    assert centres["ADMIN"]["gross"] == D("50000") and centres["SALES"]["gross"] == D("16000")
    assert centres["ADMIN"]["cost"] == D("50000") + D("1950")
    do(team, "admin", "hr.submit_payroll_run", {"run_id": r["id"]})
    c = ctx(team)
    lines = c.session.query(JournalLine).filter(JournalLine.account_code == "6200").all()
    assert {(ln.cost_centre, ln.debit) for ln in lines} == {("ADMIN", D("50000")), ("SALES", D("16000"))}


def test_advance_is_recovered_by_instalments_and_cancel_puts_it_back(team):  # type: ignore[no-untyped-def]
    with pytest.raises(InvalidInput, match="half"):
        do(team, "admin", "hr.give_advance", {"code": "E2", "amount": "20000", "emi": "9000", "reason": "Rent deposit"})
    big = run(team, "admin", "hr.give_advance", {"code": "E1", "amount": "30000", "emi": "10000", "reason": "Medical"})
    assert big.status == "pending_approval" and big.rules == ["large_advance"]
    adv = do(
        team,
        "admin",
        "hr.give_advance",
        {"code": "E2", "amount": "5000", "emi": "2000", "reason": "Rent deposit", "given_on": "2026-06-03"},
        today=JUL,
    )
    assert adv["months"] == 3 and bal(team, "1650") == D("5000")
    with pytest.raises(InvalidState, match="already has"):
        do(team, "admin", "hr.give_advance", {"code": "E2", "amount": "1000", "emi": "500", "reason": "Again"})

    r = do(team, "admin", "hr.create_payroll_run", {"period": "2026-06-01"}, today=JUL)
    d = HQ.run_detail(ctx(team), uuid.UUID(r["id"]))
    e2 = next(ln for ln in d["lines"] if ln["employee"]["code"] == "E2")
    statutory = e2["pf_employee"] + e2["esi_employee"] + e2["pt"] + e2["tds"]
    assert e2["loan_recovery"] == D("2000") and e2["net"] == e2["gross"] - statutory - D("2000")
    with pytest.raises(InvalidState, match="being recovered"):
        do(team, "admin", "hr.cancel_advance", {"loan_id": adv["id"], "reason": "wrong"})
    do(team, "admin", "hr.submit_payroll_run", {"run_id": r["id"]}, today=JUL)
    assert bal(team, "1650") == D("3000")
    assert HQ.payroll_check(ctx(team, today=JUL))["ok"]
    row = HQ.advances(ctx(team, today=JUL))["rows"][0]
    assert row["recovered"] == D("2000") and row["months_left"] == 2 and row["recoveries"][0]["amount"] == D("2000")

    do(team, "admin", "hr.cancel_payroll_run", {"run_id": r["id"], "reason": "redo"}, today=JUL)
    assert HQ.advances(ctx(team, today=JUL))["rows"][0]["recovered"] == D("0")
    assert HQ.payroll_check(ctx(team, today=JUL))["ok"]


def test_gratuity_rules() -> None:
    assert hs.service_years(date(2019, 6, 1), date(2026, 7, 31)) == (7, 2618)  # 7 years 2 months
    assert hs.service_years(date(2019, 6, 1), date(2026, 12, 31))[0] == 8  # over six months counts
    assert hs.service_years(date(2022, 6, 1), date(2026, 8, 31))[1] < hs.GRATUITY_MIN_DAYS


def test_full_and_final_settlement(team):  # type: ignore[no-untyped-def]
    do(
        team,
        "admin",
        "hr.give_advance",
        {"code": "E2", "amount": "6000", "emi": "2000", "reason": "Festival", "given_on": "2026-07-02"},
        today=JUL,
    )
    do(
        team,
        "admin",
        "hr.exit_employee",
        {"code": "E2", "exit_date": "2026-07-31", "reason": "Moving cities"},
        today=JUL,
    )
    with pytest.raises(InvalidState, match="post the payroll for July 2026"):
        do(team, "admin", "hr.settle_full_final", {"code": "E2"}, today=AUG, approvals=[fh2(team)])
    for p in ("2026-06-01", "2026-07-01"):
        r = do(team, "admin", "hr.create_payroll_run", {"period": p}, today=AUG)
        do(team, "admin", "hr.submit_payroll_run", {"run_id": r["id"]}, today=AUG, approvals=[fh2(team)])

    pre = HQ.employee_detail(ctx(team, today=AUG), "E2", pay=True)["full_final_preview"]
    # Earned leave: 18 a year, April to July is 6 days; at basic 9,000 / 26 a day.
    assert pre["leave_days"] == D("6") and pre["leave_encashment"] == D("2077")
    # 2019-06-01 to 2026-07-31: 7 years (2 months over), 15 days' basic a year.
    assert pre["service_years"] == 7 and pre["gratuity"] == D("36346")
    assert pre["loan"]["balance"] == D("4000") and pre["loan_recovery"] == D("4000")

    out = run(team, "admin", "hr.settle_full_final", {"code": "E2", "notice_short_days": 3}, today=AUG)
    assert out.status == "pending_approval" and out.rules == ["full_final"]
    ff = do(
        team, "admin", "hr.settle_full_final", {"code": "E2", "notice_short_days": 3}, today=AUG, approvals=[fh2(team)]
    )
    notice = D("1600")  # 16,000 / 30 x 3
    assert D(ff["notice_recovery"]) == notice
    assert D(ff["net"]) == D("2077") + D("36346") - notice - D("4000")
    assert bal(team, "6220") == D("2077") + D("36346") and bal(team, "1650") == 0
    assert HQ.payroll_check(ctx(team, today=AUG))["ok"]
    with pytest.raises(InvalidState, match="already settled"):
        do(team, "admin", "hr.settle_full_final", {"code": "E2"}, today=AUG, approvals=[fh2(team)])
    paid = do(team, "admin", "hr.pay_full_final", {"settlement_id": ff["id"]}, today=AUG, approvals=[fh2(team)])
    assert paid["status"] == "paid"
    assert HQ.payroll_check(ctx(team, today=AUG))["ok"]
    loans = HQ.advances(ctx(team, today=AUG))
    assert loans["rows"][0]["status"] == "closed" and loans["settlements"][0]["status"] == "paid"
    assert loans["to_settle"] == []


def test_new_employee_number_skips_codes_typed_by_hand(make_company):  # type: ignore[no-untyped-def]
    c = make_company("trading")
    do(c, "admin", "hr.create_employee", {"code": "EMP-0001", "name": "Eidaan", "join_date": "2025-01-01"})
    out = do(c, "admin", "hr.create_employee", {"name": "Mansi", "join_date": "2025-02-01"})
    assert out["code"] == "EMP-0002"
