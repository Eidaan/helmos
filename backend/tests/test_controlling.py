"""Controlling: cost and profit centres on income and expense lines, and budgets against actuals."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal as D

import pytest

from helmos.kernel import commands as bus
from helmos.kernel.errors import Forbidden, InvalidInput, InvalidState
from helmos.modules.gl import controlling as CO
from helmos.modules.ledger import service as gl
from helmos.modules.ledger.models import JournalLine

TODAY = date(2026, 12, 15)
FY = "2026-04-01"


def ctx(company, who="accountant", today=TODAY):  # type: ignore[no-untyped-def]
    c = company.ctx(who)
    c.now = datetime(today.year, today.month, today.day, 9, 30, tzinfo=UTC)
    return c


def run(company, name, payload, who="accountant", **kw):  # type: ignore[no-untyped-def]
    return bus.execute(ctx(company, who), name, payload, **kw)


def do(company, name, payload, who="accountant", **kw):  # type: ignore[no-untyped-def]
    out = run(company, name, payload, who, **kw)
    assert out.status == "done", out
    return out.result


def fh2(company) -> bus.Approval:  # type: ignore[no-untyped-def]
    return bus.Approval(str(company.users["finance_head_2"]), "Second Finance", ["finance_head"])


def expense(company, amount: str, account: str, cc: str | None, on: str = "2026-11-10", memo: str = "Expense"):  # type: ignore[no-untyped-def]
    line = {"account": account, "debit": amount}
    if cc:
        line["cost_centre"] = cc
    return do(
        company,
        "gl.post_journal",
        {"date": on, "memo": memo, "lines": [line, {"account": "1200", "credit": amount}]},
        approvals=[fh2(company)],
    )


def test_pack_seeds_centres_and_lines_carry_them(company):  # type: ignore[no-untyped-def]
    cc = CO.list_cost_centres(ctx(company))
    codes = {r["code"]: r for r in cc["rows"]}
    assert {"ADMIN", "SALES", "WH", "TRADE"} <= set(codes)
    assert codes["TRADE"]["kind"] == "profit"
    assert cc["fy_label"] == "2026-27"

    out = expense(company, "12000", "6100", "WH", memo="Warehouse rent")
    line = company.session.query(JournalLine).filter(JournalLine.account_code == "6100").one()
    assert line.cost_centre == "WH"

    after = {r["code"]: r for r in CO.list_cost_centres(ctx(company))["rows"]}
    assert after["WH"]["expense"] == D("12000") and after["WH"]["postings"] == 1

    # Reversal keeps the centre, so the centre nets to zero.
    do(company, "gl.reverse_journal", {"entry_id": out["id"], "reason": "Wrong month"}, approvals=[fh2(company)])
    again = {r["code"]: r for r in CO.list_cost_centres(ctx(company))["rows"]}
    assert again["WH"]["expense"] == 0


def test_centre_only_on_income_and_expense_lines(company):  # type: ignore[no-untyped-def]
    with pytest.raises(InvalidInput, match="income and expense lines"):
        gl.post(
            ctx(company),
            on=TODAY,
            memo="bad",
            lines=[gl.Line("1200", debit=D("10"), cost_centre="WH"), gl.Line("4900", credit=D("10"))],
        )
    with pytest.raises(InvalidInput, match="unknown cost centre"):
        expense(company, "100", "6900", "NOPE")


def test_create_switch_off_and_hierarchy(company):  # type: ignore[no-untyped-def]
    do(company, "gl.create_cost_centre", {"code": "WHNORTH", "name": "Bhiwandi warehouse", "parent": "WH"})
    with pytest.raises(InvalidInput, match="already exists"):
        do(company, "gl.create_cost_centre", {"code": "WHNORTH", "name": "Again"})
    with pytest.raises(InvalidInput, match="rolls up"):
        do(company, "gl.update_cost_centre", {"code": "WH", "parent": "WHNORTH"})
    with pytest.raises(InvalidState, match="active centre"):
        do(company, "gl.update_cost_centre", {"code": "WH", "is_active": False})

    do(company, "gl.update_cost_centre", {"code": "WHNORTH", "is_active": False, "manager": "Mansi"})
    with pytest.raises(InvalidInput, match="switched off"):
        expense(company, "100", "6900", "WHNORTH")


def test_depreciation_and_bills_carry_the_centre(company):  # type: ignore[no-untyped-def]
    do(
        company,
        "gl.post_journal",
        {
            "date": "2026-07-01",
            "memo": "Asset purchase",
            "lines": [{"account": "1890", "debit": "120000"}, {"account": "1200", "credit": "120000"}],
        },
        approvals=[fh2(company)],
    )
    a = do(
        company,
        "gl.create_asset",
        {
            "name": "Laptop for Eidaan",
            "class_code": "COMP",
            "cost": "120000",
            "put_to_use": "2026-07-10",
            "cost_centre": "SALES",
        },
    )
    do(company, "gl.capitalise_asset", {"asset_id": a["id"], "date": "2026-07-10"})
    do(company, "gl.run_depreciation", {"period_end": "2026-07-31"})
    dep = company.session.query(JournalLine).filter(JournalLine.account_code == "6800").all()
    assert dep and all(ln.cost_centre == "SALES" for ln in dep)

    with pytest.raises(InvalidInput):
        do(
            company,
            "gl.create_asset",
            {"name": "X", "class_code": "COMP", "cost": "100", "put_to_use": "2026-07-10", "cost_centre": "ZZ"},
        )


def test_budget_versions_and_maker_checker(company):  # type: ignore[no-untyped-def]
    with pytest.raises(InvalidInput, match="starts on"):
        do(company, "gl.save_budget", {"fy_start": "2026-05-01", "lines": [{"account": "6100", "annual": "1200"}]})
    with pytest.raises(InvalidInput, match="income and expense"):
        do(company, "gl.save_budget", {"fy_start": FY, "lines": [{"account": "1200", "annual": "1200"}]})
    with pytest.raises(InvalidInput, match="counted twice"):
        do(
            company,
            "gl.save_budget",
            {
                "fy_start": FY,
                "lines": [
                    {"account": "6100", "annual": "1200"},
                    {"account": "6100", "cost_centre": "WH", "annual": "100"},
                ],
            },
        )

    b = do(
        company,
        "gl.save_budget",
        {
            "fy_start": FY,
            "lines": [
                {"account": "6100", "cost_centre": "WH", "annual": "120000.10"},
                {"account": "4000", "annual": "2400000"},
            ],
        },
    )
    assert b["version"] == 1 and b["status"] == "draft" and b["total"] == "2520000.10"
    detail = CO.budget_detail(ctx(company), uuid.UUID(b["id"]))
    rent = detail["lines"][0]["months"]
    assert len(rent) == 12 and rent[0] == D("10000.00") and sum(rent) == D("120000.10")

    # The accountant cannot approve; a finance head who did not prepare it can.
    with pytest.raises(Forbidden):
        run(company, "gl.approve_budget", {"id": b["id"]})
    do(company, "gl.approve_budget", {"id": b["id"]}, who="finance_head")

    # Changing an approved budget makes version 2 as a draft; version 1 stays in force.
    v2 = do(
        company,
        "gl.save_budget",
        {"fy_start": FY, "lines": [{"account": "6100", "cost_centre": "WH", "annual": "150000"}]},
        who="finance_head",
    )
    assert v2["version"] == 2 and v2["in_force"] == 1
    with pytest.raises(InvalidState, match="prepared"):
        do(company, "gl.approve_budget", {"id": v2["id"]}, who="finance_head")
    assert CO.budget_vs_actual(ctx(company), date(2026, 4, 1))["budget"]["version"] == 1


def test_budget_against_actuals(company):  # type: ignore[no-untyped-def]
    b = do(
        company,
        "gl.save_budget",
        {
            "fy_start": FY,
            "lines": [
                {"account": "6100", "cost_centre": "WH", "annual": "120000"},
                {"account": "6900", "cost_centre": "ADMIN", "annual": "12000"},
            ],
        },
    )
    do(company, "gl.approve_budget", {"id": b["id"]}, who="finance_head")
    expense(company, "95000", "6100", "WH", on="2026-09-10")  # budget to Dec is 90,000: over
    expense(company, "8000", "6900", "ADMIN", on="2026-10-10")  # 88.9% of 9,000 to date: under the 90% warning
    expense(company, "3000", "6600", None, on="2026-11-10")  # not budgeted at all

    r = CO.budget_vs_actual(ctx(company), date(2026, 4, 1), date(2026, 12, 15))
    assert r["months_elapsed"] == 9
    rows = {(x["account"], x["cost_centre"]): x for x in r["rows"]}
    rent = rows[("6100", "WH")]
    assert rent["budget_ytd"] == D("90000.00") and rent["actual_ytd"] == D("95000")
    assert rent["variance"] == D("-5000.00") and rent["status"] == "over"
    assert rows[("6900", "ADMIN")]["status"] == "ok"
    assert rows[("6600", None)]["status"] == "unbudgeted"
    assert r["totals"]["expense"]["actual_ytd"] == D("106000")
    assert r["flags"]["over"] == 1 and r["flags"]["unbudgeted"] == 1
    assert r["monthly"][5]["actual_expense"] == D("95000") and r["monthly"][9]["actual_expense"] is None

    only_wh = CO.budget_vs_actual(ctx(company), date(2026, 4, 1), date(2026, 12, 15), "WH")
    assert [x["account"] for x in only_wh["rows"]] == ["6100"]

    pnl = CO.cost_centre_pnl(ctx(company), date(2026, 4, 1), date(2026, 12, 15))
    by = {s["centre"]: s for s in pnl["summary"]}
    assert by["WH"]["expense"] == D("95000") and by[None]["expense"] == D("3000")


def test_suggest_budget_from_last_year(company):  # type: ignore[no-untyped-def]
    expense(company, "10000", "6300", "WH", on="2026-11-05")
    s = CO.suggest_budget(ctx(company), date(2027, 4, 1), D("10"))
    line = next(x for x in s["lines"] if x["account"] == "6300")
    assert s["based_on"] == "2026-27" and line["cost_centre"] == "WH"
    assert line["months"][7] == D("11000") and line["total"] == D("11000")
