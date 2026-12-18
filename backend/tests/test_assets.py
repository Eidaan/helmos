"""Finance depth: fixed asset register, depreciation, disposals, recurring journals and accruals."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP
from decimal import Decimal as D

import pytest

from helmos.kernel import commands as bus
from helmos.kernel.errors import InvalidInput, InvalidState
from helmos.modules.gl import asset_queries as AQ
from helmos.modules.ledger import service as gl

TODAY = date(2026, 12, 15)
C = D("0.01")


def ctx(company, who="accountant", today=TODAY):  # type: ignore[no-untyped-def]
    c = company.ctx(who)
    c.now = datetime(today.year, today.month, today.day, 9, 30, tzinfo=UTC)
    return c


def run(company, who, name, payload, today=TODAY, **kw):  # type: ignore[no-untyped-def]
    return bus.execute(ctx(company, who, today), name, payload, **kw)


def do(company, name, payload, who="accountant", today=TODAY, **kw):  # type: ignore[no-untyped-def]
    out = run(company, who, name, payload, today, **kw)
    assert out.status == "done", out
    return out.result


def fh2(company) -> bus.Approval:  # type: ignore[no-untyped-def]
    return bus.Approval(str(company.users["finance_head_2"]), "Second Finance", ["finance_head"])


def bal(company, code: str) -> D:  # type: ignore[no-untyped-def]
    return gl.balances(ctx(company), codes=[code]).get(code, D("0"))


def fund_clearing(company, amount: str, on: str = "2026-07-01") -> None:  # type: ignore[no-untyped-def]
    """A supplier bill for an asset lands in the clearing account; a journal stands in for it here."""
    do(
        company,
        "gl.post_journal",
        {
            "date": on,
            "memo": "Asset purchase awaiting capitalisation",
            "lines": [{"account": "1890", "debit": amount}, {"account": "1200", "credit": amount}],
        },
        approvals=[fh2(company)],
    )


def laptop(company, cost: str = "120000", put_to_use: str = "2026-07-10") -> str:  # type: ignore[no-untyped-def]
    a = do(
        company,
        "gl.create_asset",
        {"name": "Laptop for Eidaan", "class_code": "COMP", "cost": cost, "put_to_use": put_to_use, "serial_no": "SN1"},
    )
    return a["id"]


def slm_month(cost: D, residual: D, months: int, days: int, in_month: int) -> D:
    return ((cost - residual) / months * days / in_month).quantize(C, ROUND_HALF_UP)


def test_straight_line_capitalise_and_monthly_runs(company):  # type: ignore[no-untyped-def]
    fund_clearing(company, "120000")
    aid = laptop(company)
    draft = AQ.asset_detail(ctx(company), uuid.UUID(aid))
    assert draft["status"] == "draft" and draft["residual"] == D("6000.00") and draft["life_months"] == 36

    out = do(company, "gl.capitalise_asset", {"asset_id": aid, "date": "2026-07-10"})
    assert out["cost"] == "120000.00"
    assert bal(company, "1810") == D("120000") and bal(company, "1890") == 0
    with pytest.raises(InvalidState, match="already active"):
        do(company, "gl.capitalise_asset", {"asset_id": aid})

    jul = slm_month(D(120000), D(6000), 36, 22, 31)
    r1 = do(company, "gl.run_depreciation", {"period_end": "2026-07-31"})
    assert D(r1["total"]) == jul and r1["assets"] == 1 and r1["journal"]
    with pytest.raises(InvalidState, match="already run"):
        do(company, "gl.run_depreciation", {"period_end": "2026-07-31"})
    with pytest.raises(InvalidState, match="August 2026 first"):
        do(company, "gl.run_depreciation", {"period_end": "2026-09-30"})
    with pytest.raises(InvalidInput, match="last day of a month"):
        do(company, "gl.run_depreciation", {"period_end": "2026-08-15"})
    with pytest.raises(InvalidInput, match="once it has ended"):
        do(company, "gl.run_depreciation", {"period_end": "2026-12-31"})

    aug = slm_month(D(120000), D(6000), 36, 31, 31)
    r2 = do(company, "gl.run_depreciation", {"period_end": "2026-08-31"})
    assert D(r2["total"]) == aug
    assert bal(company, "1815") == -(jul + aug) and bal(company, "6800") == jul + aug

    reg = AQ.asset_register(ctx(company))
    comp = next(c for c in reg["classes"] if c["class_code"] == "COMP")
    assert comp["cost"] == D(120000) and comp["accumulated"] == jul + aug and comp["difference"] == 0
    detail = AQ.asset_detail(ctx(company), uuid.UUID(aid))
    assert [h["amount"] for h in detail["history"]] == [jul, aug]
    assert detail["forecast"][0]["amount"] == aug and len(detail["journals"]) == 3

    # The register's accounts are kept by the register.
    with pytest.raises(InvalidInput, match="fixed asset register"):
        do(
            company,
            "gl.post_journal",
            {"memo": "Top up", "lines": [{"account": "1810", "debit": "10"}, {"account": "1200", "credit": "10"}]},
        )


def test_written_down_value_needs_approval_and_stops_at_residual(company):  # type: ignore[no-untyped-def]
    fund_clearing(company, "800000")
    car = do(
        company,
        "gl.create_asset",
        {"name": "Delivery van", "class_code": "VEH", "cost": "800000", "put_to_use": "2026-07-01"},
    )
    out = run(company, "accountant", "gl.capitalise_asset", {"asset_id": car["id"], "date": "2026-07-01"})
    assert out.status == "pending_approval" and "capitalise_asset" in out.rules
    do(company, "gl.capitalise_asset", {"asset_id": car["id"], "date": "2026-07-01"}, approvals=[fh2(company)])
    jul = (D(800000) * D("31.23") / 1200).quantize(C, ROUND_HALF_UP)
    aug = ((D(800000) - jul) * D("31.23") / 1200).quantize(C, ROUND_HALF_UP)
    assert D(do(company, "gl.run_depreciation", {"period_end": "2026-07-31"})["total"]) == jul
    assert D(do(company, "gl.run_depreciation", {"period_end": "2026-08-31"})["total"]) == aug

    # A small asset with a high residual stops at its residual value.
    fund_clearing(company, "10000", on="2026-08-31")
    chair = do(
        company,
        "gl.create_asset",
        {
            "name": "Chair",
            "class_code": "FURN",
            "cost": "10000",
            "residual": "9990",
            "life_months": 1,
            "put_to_use": "2026-09-01",
        },
    )
    do(company, "gl.capitalise_asset", {"asset_id": chair["id"], "date": "2026-09-01"})
    do(company, "gl.run_depreciation", {"period_end": "2026-09-30"})
    do(company, "gl.run_depreciation", {"period_end": "2026-10-31"})
    d = AQ.asset_detail(ctx(company), uuid.UUID(chair["id"]))
    assert d["accumulated"] == D("10") and d["book_value"] == D("9990") and d["forecast"] == []


def test_disposal_books_depreciation_to_the_day_and_the_gain_or_loss(company):  # type: ignore[no-untyped-def]
    fund_clearing(company, "240000")
    a1, a2 = laptop(company), laptop(company)
    for a in (a1, a2):
        do(company, "gl.capitalise_asset", {"asset_id": a, "date": "2026-07-10"})
    do(company, "gl.run_depreciation", {"period_end": "2026-07-31"})
    with pytest.raises(InvalidInput, match="depreciated up to"):
        do(
            company,
            "gl.dispose_asset",
            {"asset_id": a1, "date": "2026-07-20", "reason": "sold"},
            approvals=[fh2(company)],
        )

    jul = slm_month(D(120000), D(6000), 36, 22, 31)
    part = slm_month(D(120000), D(6000), 36, 15, 31)
    out = run(
        company,
        "accountant",
        "gl.dispose_asset",
        {"asset_id": a1, "date": "2026-08-15", "kind": "sale", "proceeds": "118000", "reason": "Sold to Mansi"},
    )
    assert out.status == "pending_approval"
    res = do(
        company,
        "gl.dispose_asset",
        {"asset_id": a1, "date": "2026-08-15", "kind": "sale", "proceeds": "118000", "reason": "Sold to Mansi"},
        approvals=[fh2(company)],
    )
    nbv = D(120000) - jul - part
    assert D(res["depreciation_to_date"]) == part and D(res["gain"]) == D(118000) - nbv
    assert bal(company, "4910") == -(D(118000) - nbv)

    res2 = do(
        company,
        "gl.dispose_asset",
        {"asset_id": a2, "date": "2026-08-15", "kind": "scrap", "reason": "Screen broken"},
        approvals=[fh2(company)],
    )
    assert D(res2["gain"]) == -nbv and bal(company, "6960") == nbv
    # Both are gone from the books and from the next run.
    assert bal(company, "1810") == 0 and bal(company, "1815") == 0
    r = do(company, "gl.run_depreciation", {"period_end": "2026-08-31"})
    assert r["total"] == "0" and r["journal"] is None
    with pytest.raises(InvalidState, match="disposed"):
        do(company, "gl.dispose_asset", {"asset_id": a1, "reason": "again"}, approvals=[fh2(company)])


def test_capitalisation_checks_the_clearing_account_and_the_limit(company):  # type: ignore[no-untyped-def]
    aid = laptop(company)
    with pytest.raises(InvalidState, match="waiting in 1890"):
        do(company, "gl.capitalise_asset", {"asset_id": aid, "date": "2026-07-10"})
    do(company, "gl.capitalise_asset", {"asset_id": aid, "date": "2026-07-10", "credit_account": "1200"})
    assert bal(company, "1810") == D(120000)
    small = laptop(company, cost="3000")
    with pytest.raises(InvalidInput, match="capitalisation limit"):
        do(company, "gl.capitalise_asset", {"asset_id": small, "credit_account": "1200"})
    with pytest.raises(InvalidInput, match="unknown asset class"):
        do(
            company,
            "gl.create_asset",
            {"name": "Xerox", "class_code": "NOPE", "cost": "9000", "put_to_use": "2026-07-01"},
        )


def test_recurring_journal_catches_up_and_ends(company):  # type: ignore[no-untyped-def]
    rent = do(
        company,
        "gl.create_recurring_journal",
        {
            "name": "Office rent",
            "memo": "Office rent",
            "lines": [{"account": "6100", "debit": "50000"}, {"account": "1200", "credit": "50000"}],
            "day": 5,
            "start_date": "2026-09-01",
            "end_date": "2026-11-30",
        },
    )
    assert rent["next_date"] == "2026-09-05"
    out = do(company, "gl.post_due_journals", {})
    assert [p["date"] for p in out["posted"]] == ["2026-09-05", "2026-10-05", "2026-11-05"]
    assert bal(company, "6100") == D(150000)
    assert do(company, "gl.post_due_journals", {})["posted"] == []
    rows = AQ.list_recurring(ctx(company))["rows"]
    assert rows[0]["status"] == "ended" and rows[0]["posted_count"] == 3
    with pytest.raises(InvalidInput, match="already exists"):
        do(
            company,
            "gl.create_recurring_journal",
            {
                "name": "Office rent",
                "memo": "Another one",
                "lines": [{"account": "6100", "debit": "1"}, {"account": "1200", "credit": "1"}],
                "start_date": "2026-09-01",
            },
        )
    with pytest.raises(InvalidInput, match="kept by"):
        do(
            company,
            "gl.create_recurring_journal",
            {
                "name": "Bad",
                "memo": "Another one",
                "lines": [{"account": "1810", "debit": "1"}, {"account": "1200", "credit": "1"}],
                "start_date": "2026-09-01",
            },
        )


def test_accruals_reverse_on_the_first_of_the_next_month(company):  # type: ignore[no-untyped-def]
    do(
        company,
        "gl.create_recurring_journal",
        {
            "name": "Audit fee accrual",
            "memo": "Audit fee for the month",
            "lines": [
                {"account": "6600", "debit": "20000", "note": "statutory audit"},
                {"account": "2360", "credit": "20000"},
            ],
            "day": 31,
            "start_date": "2026-10-01",
            "auto_reverse": True,
        },
    )
    out = do(company, "gl.post_due_journals", {})
    assert [p["date"] for p in out["posted"]] == ["2026-10-31", "2026-11-30"]
    assert [r["date"] for r in out["reversed"]] == ["2026-11-01", "2026-12-01"]
    assert bal(company, "2360") == 0
    je = gl.balances(ctx(company), end=date(2026, 10, 31), codes=["2360"])
    assert je["2360"] == D(-20000)

    # A manual accrual with a reversal date.
    with pytest.raises(InvalidInput, match="after the journal date"):
        do(
            company,
            "gl.post_journal",
            {
                "date": "2026-11-30",
                "memo": "Electricity accrual",
                "reverse_on": "2026-11-30",
                "lines": [{"account": "6900", "debit": "4000"}, {"account": "2360", "credit": "4000"}],
            },
        )
    j = do(
        company,
        "gl.post_journal",
        {
            "date": "2026-11-30",
            "memo": "Electricity accrual",
            "reverse_on": "2026-12-01",
            "lines": [{"account": "6900", "debit": "4000", "note": "Nov bill"}, {"account": "2360", "credit": "4000"}],
        },
    )
    assert AQ.list_recurring(ctx(company))["due_reversals"][0]["number"] == j["number"]
    out = do(company, "gl.post_due_journals", {})
    assert out["reversed"][0]["reverses"] == j["number"] and bal(company, "2360") == 0


def test_pause_skips_the_gap_and_payables_are_controlled(company):  # type: ignore[no-untyped-def]
    r = do(
        company,
        "gl.create_recurring_journal",
        {
            "name": "Software",
            "memo": "Software subscription",
            "lines": [{"account": "6900", "debit": "1000"}, {"account": "1200", "credit": "1000"}],
            "start_date": "2026-11-01",
        },
        today=date(2026, 10, 20),
    )
    do(company, "gl.update_recurring_journal", {"id": r["id"], "action": "pause"}, today=date(2026, 10, 20))
    assert do(company, "gl.post_due_journals", {})["posted"] == []
    res = do(company, "gl.update_recurring_journal", {"id": r["id"], "action": "resume"})
    assert res["next_date"] == "2027-01-01"
    with pytest.raises(InvalidInput, match="supplier ledger"):
        do(
            company,
            "gl.post_journal",
            {"memo": "Clear", "lines": [{"account": "2100", "debit": "10"}, {"account": "1200", "credit": "10"}]},
        )
