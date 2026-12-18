from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal as D

import pytest
from sqlalchemy import select

from helmos.agents import Trigger, run_agent
from helmos.kernel import commands as bus
from helmos.kernel import inbox
from helmos.kernel.errors import Forbidden, InvalidInput, InvalidState
from helmos.kernel.models import InboxItem
from helmos.modules.gl import queries as GQ
from helmos.modules.gl.gst import set_off
from helmos.modules.ledger import service as gl
from helmos.modules.ledger.models import PeriodLock

TODAY = date(2026, 6, 15)


def ctx(company, who="admin", today=TODAY):  # type: ignore[no-untyped-def]
    c = company.ctx(who)
    c.now = datetime(today.year, today.month, today.day, 9, 30, tzinfo=UTC)
    return c


def run(company, who, name, payload, today=TODAY, **kw):  # type: ignore[no-untyped-def]
    return bus.execute(ctx(company, who, today), name, payload, **kw)


def do(company, who, name, payload, today=TODAY):  # type: ignore[no-untyped-def]
    out = run(company, who, name, payload, today)
    assert out.status == "done", out
    return out.result


def jv(on: str, memo: str, *lines: tuple[str, str, str]) -> dict:  # type: ignore[type-arg]
    return {"date": on, "memo": memo, "lines": [{"account": a, "debit": d, "credit": c} for a, d, c in lines]}


def sell(company, stock, on: str, customer: str = "c1", sku: str = "MUG-01", qty: str = "10") -> dict:  # type: ignore[type-arg]
    inv = do(
        company,
        "accountant",
        "o2c.create_invoice",
        {"customer_id": stock[customer], "date": on, "lines": [{"sku": sku, "qty": qty}]},
    )
    return do(company, "accountant", "o2c.submit_invoice", {"invoice_id": inv["id"]})


# ------------------------------------------------------------------ set-off rules


def test_gst_set_off_follows_the_statutory_order():
    so = set_off(
        {"igst": D("1000"), "cgst": D("500"), "sgst": D("500")},
        {"igst": D("1200"), "cgst": D("100"), "sgst": D("900")},
    )
    # IGST credit pays IGST 1000, then 200 of CGST.
    assert so.used[("igst", "igst")] == D("1000") and so.used[("igst", "cgst")] == D("200")
    # CGST credit pays CGST next; SGST credit pays SGST and never CGST.
    assert so.used[("cgst", "cgst")] == D("100")
    assert so.used[("sgst", "sgst")] == D("500") and ("sgst", "cgst") not in so.used
    assert so.cash == {"igst": 0, "cgst": D("200"), "sgst": 0}
    assert so.carry_forward == {"igst": 0, "cgst": 0, "sgst": D("400")}


def test_gst_set_off_with_no_credit_is_all_cash():
    so = set_off({"igst": D("0"), "cgst": D("90"), "sgst": D("90")}, {})
    assert so.cash_total == D("180") and not so.used


# ------------------------------------------------------------------ accounts


def test_chart_comes_from_the_pack(company):
    accounts = {a["code"]: a for a in GQ.list_accounts(ctx(company))}
    assert accounts["1500"]["name"] == "Input CGST" and accounts["1500"]["system_role"] == "cgst_in"
    assert accounts["1300"]["control"] is True
    assert accounts["6100"]["parent"] == "6000" and accounts["6100"]["type"] == "expense"


def test_create_and_switch_off_accounts(company):
    do(company, "finance_head", "gl.create_account", {"code": "6150", "name": "Office upkeep", "parent": "6000"})
    acc = {a["code"]: a for a in GQ.list_accounts(ctx(company))}["6150"]
    assert acc["type"] == "expense"
    with pytest.raises(InvalidInput, match="already exists"):
        do(company, "finance_head", "gl.create_account", {"code": "6150", "name": "Again", "parent": "6000"})
    with pytest.raises(InvalidInput, match="must be expense too"):
        do(
            company,
            "finance_head",
            "gl.create_account",
            {"code": "6160", "name": "Wrong type", "parent": "6000", "type": "asset"},
        )
    with pytest.raises(InvalidInput, match="needs a type"):
        do(company, "finance_head", "gl.create_account", {"code": "7000", "name": "Other"})

    # In use by the system: stays on. Holding a balance: stays on.
    with pytest.raises(InvalidState, match="automatic postings"):
        do(company, "finance_head", "gl.update_account", {"code": "1200", "is_active": False})
    do(
        company,
        "accountant",
        "gl.post_journal",
        jv("2026-06-10", "Office cleaning June", ("6150", "800", "0"), ("1100", "0", "800")),
    )
    with pytest.raises(InvalidState, match="balance"):
        do(company, "finance_head", "gl.update_account", {"code": "6150", "is_active": False})
    do(company, "finance_head", "gl.create_account", {"code": "6170", "name": "Unused", "parent": "6000"})
    do(company, "finance_head", "gl.update_account", {"code": "6170", "is_active": False})
    with pytest.raises(InvalidInput, match="inactive"):
        do(
            company,
            "accountant",
            "gl.post_journal",
            jv("2026-06-10", "Office cleaning June", ("6170", "1", "0"), ("1100", "0", "1")),
        )


# ------------------------------------------------------------------ manual journals


def test_manual_journal_posts_and_balances(company):
    out = do(
        company,
        "accountant",
        "gl.post_journal",
        jv("2026-06-05", "Warehouse rent for June", ("6100", "45000", "0"), ("1200", "0", "45000"))
        | {"reference": "NEFT 1"},
    )
    assert out["number"].startswith("JV/")
    j = GQ.get_journal(ctx(company), out["id"])
    assert j["source_type"] == "manual" and j["memo"].endswith("(ref NEFT 1)")
    assert [(ln["account"], ln["debit"], ln["credit"]) for ln in j["lines"]] == [
        ("6100", D("45000"), 0),
        ("1200", 0, D("45000")),
    ]
    assert gl.trial_balance(ctx(company))["balanced"]
    company.session.commit()  # the deferred balance trigger agrees


def test_manual_journal_guards(company):
    with pytest.raises(InvalidInput, match="does not balance"):
        do(
            company,
            "accountant",
            "gl.post_journal",
            jv("2026-06-05", "Unbalanced", ("6100", "10", "0"), ("1200", "0", "9")),
        )
    with pytest.raises(InvalidInput, match="future"):
        do(
            company,
            "accountant",
            "gl.post_journal",
            jv("2026-06-16", "Next week rent", ("6100", "10", "0"), ("1200", "0", "10")),
        )
    with pytest.raises(InvalidInput, match="customer ledger"):
        do(
            company,
            "accountant",
            "gl.post_journal",
            jv("2026-06-05", "Write off Konkan", ("6900", "10", "0"), ("1300", "0", "10")),
        )
    with pytest.raises(InvalidInput, match="unknown accounts"):
        do(
            company,
            "accountant",
            "gl.post_journal",
            jv("2026-06-05", "Typo account", ("9999", "10", "0"), ("1200", "0", "10")),
        )
    with pytest.raises(Forbidden):
        do(
            company,
            "sales_exec",
            "gl.post_journal",
            jv("2026-06-05", "Not my job", ("6100", "10", "0"), ("1200", "0", "10")),
        )


def test_large_or_gst_journals_need_a_finance_head(company):
    big = jv("2026-06-30", "Salaries for June", ("6200", "185000", "0"), ("1200", "0", "185000"))
    out = run(company, "accountant", "gl.post_journal", big)
    assert out.status == "pending_approval" and out.rules == ["large_manual_journal"]
    item = company.session.get(InboxItem, out.inbox_item_id)
    assert item.amount == D("185000") and "Salaries for June" in item.title

    gst = jv(
        "2026-06-12",
        "Electricity bill for June",
        ("6300", "8400", "0"),
        ("1500", "756", "0"),
        ("1510", "756", "0"),
        ("1200", "0", "9912"),
    )
    assert run(company, "accountant", "gl.post_journal", gst).rules == ["manual_journal_touches_gst"]
    # The finance head who asks cannot approve their own request; a second one can.
    out = run(company, "finance_head", "gl.post_journal", gst)
    assert out.status == "pending_approval"
    with pytest.raises(Forbidden):
        inbox.approve(ctx(company, "finance_head"), out.inbox_item_id)
    res = inbox.approve(ctx(company, "finance_head_2"), out.inbox_item_id)
    assert res["outcome"]["status"] == "done"


def test_reverse_a_manual_journal_only(company, stock):
    je = do(
        company,
        "accountant",
        "gl.post_journal",
        jv("2026-06-05", "Rent paid twice by mistake", ("6100", "45000", "0"), ("1200", "0", "45000")),
    )
    out = run(company, "accountant", "gl.reverse_journal", {"entry_id": je["id"], "reason": "duplicate"})
    assert out.status == "pending_approval"
    res = inbox.approve(ctx(company, "finance_head"), out.inbox_item_id)
    rev = res["outcome"]["result"]
    assert rev["reverses"] == je["number"]
    assert GQ.get_journal(ctx(company), je["id"])["reversed_by"] == rev["number"]
    assert gl.balances(ctx(company), codes=["6100"]).get("6100", 0) == 0
    with pytest.raises(InvalidState, match="already reversed"):
        gl.reverse(ctx(company), je["id"], on=TODAY, memo="again")
    with pytest.raises(InvalidState, match="itself a reversal"):
        bus.execute(
            ctx(company, "admin"),
            "gl.reverse_journal",
            {"entry_id": rev["id"], "reason": "undo"},
            approvals=[_fh2(company)],
        )

    posted = sell(company, stock, "2026-06-10")
    from helmos.modules.o2c.models import SalesInvoice

    inv = company.session.get(SalesInvoice, posted["id"])
    with pytest.raises(InvalidState, match="cancel the document"):
        bus.execute(
            ctx(company, "admin"),
            "gl.reverse_journal",
            {"entry_id": str(inv.journal_entry_id), "reason": "wrong"},
            approvals=[_fh2(company)],
        )


def _fh2(company):  # type: ignore[no-untyped-def]
    return bus.Approval(str(company.users["finance_head_2"]), "Second Finance", ["finance_head"])


# ------------------------------------------------------------------ period close


def test_locked_period_refuses_postings_and_reopen_needs_admin(company, stock):
    sell(company, stock, "2026-05-20")
    do(company, "finance_head", "gl.lock_period", {"through": "2026-05-31", "reason": "May close"})
    assert gl.locked_through(ctx(company)) == date(2026, 5, 31)
    with pytest.raises(InvalidState, match="closed up to 2026-05-31"):
        do(
            company,
            "accountant",
            "gl.post_journal",
            jv("2026-05-31", "Late May rent", ("6100", "10", "0"), ("1200", "0", "10")),
        )
    with pytest.raises(InvalidState, match="closed"):
        sell(company, stock, "2026-05-28")
    with pytest.raises(InvalidState, match="closed"):
        do(
            company,
            "accountant",
            "o2c.record_payment",
            {"customer_id": stock["c1"], "amount": "100", "date": "2026-05-30"},
        )
    # June is open.
    do(
        company,
        "accountant",
        "gl.post_journal",
        jv("2026-06-01", "June rent", ("6100", "10", "0"), ("1200", "0", "10")),
    )

    with pytest.raises(InvalidInput, match="yesterday"):
        do(company, "finance_head", "gl.lock_period", {"through": "2026-06-15"})
    with pytest.raises(InvalidState, match="already closed"):
        do(company, "finance_head", "gl.lock_period", {"through": "2026-05-31"})

    out = run(company, "finance_head", "gl.lock_period", {"through": "2026-04-30", "reason": "fix a May entry"})
    assert out.status == "pending_approval" and out.rules == ["reopen_period"]
    inbox.approve(ctx(company, "admin"), out.inbox_item_id)
    assert gl.locked_through(ctx(company)) == date(2026, 4, 30)
    hist = GQ.lock_status(ctx(company))["history"]
    assert [h["locked_through"] for h in hist] == [date(2026, 4, 30), date(2026, 5, 31)]


def test_draft_invoices_block_a_close(company, stock):
    do(
        company,
        "accountant",
        "o2c.create_invoice",
        {"customer_id": stock["c1"], "date": "2026-05-29", "lines": [{"sku": "TEA-500", "qty": "1"}]},
    )
    with pytest.raises(InvalidState, match="draft invoice"):
        do(company, "finance_head", "gl.lock_period", {"through": "2026-05-31"})


def test_period_locks_are_append_only(company):
    do(company, "finance_head", "gl.lock_period", {"through": "2026-05-31"})
    company.session.commit()
    from sqlalchemy.exc import ProgrammingError

    with pytest.raises(ProgrammingError, match="append-only"):
        lock = company.session.execute(select(PeriodLock)).scalar_one()
        lock.locked_through = date(2026, 1, 31)
        company.session.flush()
    company.session.rollback()


# ------------------------------------------------------------------ statements


def test_profit_and_loss_and_balance_sheet_agree(company, stock):
    vik = _fh2(company)
    bus.execute(
        ctx(company, "accountant"),
        "gl.post_journal",
        jv("2026-04-01", "Capital introduced", ("1200", "500000", "0"), ("3000", "0", "500000")),
        approvals=[vik],
    )
    sell(company, stock, "2026-05-10", qty="100")  # 19950 + 18% intra
    sell(company, stock, "2026-06-03", customer="c2", sku="KETTLE-2L", qty="4")  # 5800 + 18% IGST
    do(
        company,
        "accountant",
        "gl.post_journal",
        jv("2026-05-05", "Warehouse rent for May", ("6100", "45000", "0"), ("1200", "0", "45000")),
    )
    do(
        company,
        "accountant",
        "gl.post_journal",
        jv("2026-06-05", "Warehouse rent for June", ("6100", "45000", "0"), ("1200", "0", "45000")),
    )
    do(
        company,
        "accountant",
        "o2c.record_payment",
        {"customer_id": stock["c1"], "amount": "10000", "date": "2026-06-08"},
    )

    # Each delivery also posts its cost: 100 mugs at 110 in May, 4 kettles at 900 in June.
    pl = GQ.profit_and_loss(ctx(company), date(2026, 6, 1), date(2026, 6, 30))
    assert pl["total_income"] == D("5800") and pl["total_expenses"] == D("45000") + D("3600")
    assert pl["net_profit"] == D("-42800")
    # The previous period is the 30 days just before: 2 May to 31 May.
    assert pl["previous"]["start"] == date(2026, 5, 2)
    assert pl["previous"]["total_income"] == D("19950") and pl["previous"]["total_expenses"] == D("56000")

    bs = GQ.balance_sheet(ctx(company), date(2026, 6, 30))
    assert bs["balanced"]
    eq = {e["name"]: e["amount"] for e in bs["equity"]}
    assert eq["Surplus in profit and loss"] == D("19950") + D("5800") - D("90000") - D("14600")
    assets = {a["code"]: a["amount"] for a in bs["assets"]}
    assert assets["1200"] == D("500000") - D("90000") + D("10000")
    assert assets["1400"] == D("440000") - D("14600")
    # As of the end of April: the capital, and the stock received last year (its bill still due).
    april = GQ.balance_sheet(ctx(company), date(2026, 4, 30))
    assert april["total_assets"] == D("940000") and april["balanced"]

    dash = GQ.dashboard(ctx(company, today=date(2026, 6, 30)), months=3)
    by = {m["month"]: m for m in dash["months"]}
    assert list(by) == ["2026-04", "2026-05", "2026-06"]
    assert by["2026-06"]["net_profit"] == D("-42800") and by["2026-05"]["income"] == D("19950")
    assert by["2026-06"]["collected"] == D("10000")
    assert dash["cash_now"] == by["2026-06"]["cash"] == D("420000")
    mix = {m["name"]: m["amount"] for m in dash["expense_mix"]}
    assert mix["Rent"] == D("90000") and mix["Cost of goods sold"] == D("14600")
    # Average spend over the full months before June (April had none): May only.
    assert dash["monthly_spend"] == D("56000") and dash["cover_months"] == D("7.5")


def test_account_ledger_has_running_balance(company):
    for day, amt in (("2026-05-05", "100"), ("2026-06-02", "200"), ("2026-06-09", "300")):
        do(
            company,
            "accountant",
            "gl.post_journal",
            jv(day, "Petty office cash use", ("6900", amt, "0"), ("1100", "0", amt)),
        )
    led = GQ.account_ledger(ctx(company), "6900", date(2026, 6, 1), date(2026, 6, 30))
    assert led["opening"] == D("100") and led["closing"] == D("600")
    assert [ln["balance"] for ln in led["lines"]] == [D("300"), D("600")]
    cash = GQ.account_ledger(ctx(company), "1100", date(2026, 6, 1), date(2026, 6, 30))
    assert cash["opening"] == D("-100") and cash["closing"] == D("-600")


# ------------------------------------------------------------------ GST


def test_gst_settlement_uses_credit_then_bank(company, stock):
    sell(company, stock, "2026-05-10", qty="100")  # tax 1795.50 + 1795.50, rounds to the rupee on the total
    bus.execute(
        ctx(company, "accountant"),
        "gl.post_journal",
        jv(
            "2026-05-12",
            "Electricity bill for May",
            ("6300", "8400", "0"),
            ("1500", "756", "0"),
            ("1510", "756", "0"),
            ("1200", "0", "9912"),
        ),
        approvals=[_fh2(company)],
    )
    summary = GQ.gst_summary(ctx(company), date(2026, 5, 1), date(2026, 5, 31))
    assert summary["supplies"][0]["rate"] == D("18") and summary["supplies"][0]["supply"] == "intra_state"
    assert summary["output_tax"]["cgst"] == D("1795.50") and summary["input_credit"]["cgst"] == D("756")
    assert summary["to_pay_from_bank"] == D("2079") and summary["paid"] is None

    out = run(
        company, "accountant", "gl.settle_gst", {"period_end": "2026-05-31", "date": "2026-06-10", "reference": "CPIN1"}
    )
    assert out.status == "pending_approval" and out.rules == ["settle_gst"]
    item = company.session.get(InboxItem, out.inbox_item_id)
    assert item.amount == D("2079")
    res = inbox.approve(ctx(company, "finance_head"), out.inbox_item_id)["outcome"]["result"]
    assert D(res["paid_from_bank"]) == D("2079")
    bal = gl.balances(ctx(company), codes=["2200", "2210", "1500", "1510"])
    assert all(v == 0 for v in bal.values())
    assert GQ.gst_summary(ctx(company), date(2026, 5, 1), date(2026, 5, 31))["paid"] is not None

    approve = [_fh2(company)]
    with pytest.raises(InvalidState, match="already paid"):
        bus.execute(ctx(company, "accountant"), "gl.settle_gst", {"period_end": "2026-05-31"}, approvals=approve)
    with pytest.raises(InvalidState, match="later period"):
        bus.execute(ctx(company, "accountant"), "gl.settle_gst", {"period_end": "2026-04-30"}, approvals=approve)
    with pytest.raises(InvalidState, match="no GST is owed"):
        bus.execute(ctx(company, "accountant"), "gl.settle_gst", {"period_end": "2026-06-14"}, approvals=approve)
    assert GQ.output_gst_check(ctx(company))["difference"] == 0


def test_settle_gst_leaves_unused_credit(company, stock):
    sell(company, stock, "2026-05-10", customer="c2", sku="TEA-500", qty="10")  # 2400 @5% IGST = 120
    bus.execute(
        ctx(company, "accountant"),
        "gl.post_journal",
        jv(
            "2026-05-12",
            "Freight for May",
            ("6500", "5000", "0"),
            ("1500", "300", "0"),
            ("1510", "300", "0"),
            ("1200", "0", "5600"),
        ),
        approvals=[_fh2(company)],
    )
    res = bus.execute(
        ctx(company, "accountant"), "gl.settle_gst", {"period_end": "2026-05-31"}, approvals=[_fh2(company)]
    ).result
    assert D(res["paid_from_bank"]) == 0
    assert {k: D(v) for k, v in res["credit_used"].items()} == {"igst": 0, "cgst": D("120"), "sgst": 0}
    bal = gl.balances(ctx(company), codes=["1500", "1510", "2220"])
    assert bal["1500"] == D("180") and bal["1510"] == D("300") and bal["2220"] == 0


# ------------------------------------------------------------------ books watch agent


def test_books_watch_flags_odd_journals_and_suggests_close(company, stock):
    c = ctx(company, "accountant", today=date(2026, 6, 14))  # a Sunday is 2026-06-14
    bus.execute(c, "gl.post_journal", jv("2026-06-14", "Adjustment", ("6900", "75000", "0"), ("1200", "0", "75000")))
    bus.execute(
        c,
        "gl.post_journal",
        jv("2026-06-10", "Warehouse rent for June", ("6100", "45000", "0"), ("1200", "0", "45000")),
    )
    sell(company, stock, "2026-05-20")

    res = run_agent(ctx(company, "admin"), "books_watch", Trigger("schedule"))
    flags = [d for d in res.decisions if d["decision"] == "flagged"]
    assert len(flags) == 1 and "Check journal JV/" in flags[0]["reason"]
    item = company.session.get(InboxItem, flags[0]["inbox_item_id"])
    assert "round sum" in item.summary and "Sunday" in item.summary and "does not say" in item.summary
    close = [d for d in res.decisions if d["command"] == "gl.lock_period"]
    assert close and close[0]["decision"] == "inbox"  # L1: always waits for a person

    # A second run does not repeat itself.
    again = run_agent(ctx(company, "admin"), "books_watch", Trigger("schedule"))
    assert not [d for d in again.decisions if d["decision"] in ("flagged", "inbox")]

    # A person approves the close; May is now locked.
    inbox.approve(ctx(company, "finance_head"), close[0]["inbox_item_id"])
    assert gl.locked_through(ctx(company)) == date(2026, 5, 31)


def test_books_watch_holds_the_close_when_suspense_is_not_empty(company):
    bus.execute(
        ctx(company, "accountant"),
        "gl.post_journal",
        jv("2026-06-02", "Unidentified bank receipt, to be traced", ("1200", "3000", "0"), ("1900", "0", "3000")),
    )
    res = run_agent(ctx(company, "admin"), "books_watch", Trigger("schedule"))
    titles = [d["reason"] for d in res.decisions if d["decision"] == "flagged"]
    assert any("Suspense holds" in t for t in titles)
    assert not [d for d in res.decisions if d["command"] == "gl.lock_period"]


def test_rls_isolates_journals(make_company):
    a = make_company()
    b = make_company()
    do(
        a,
        "accountant",
        "gl.post_journal",
        jv("2026-06-05", "Only in company A", ("6100", "10", "0"), ("1200", "0", "10")),
    )
    do(a, "finance_head", "gl.lock_period", {"through": "2026-05-31"})
    a.session.commit()
    assert GQ.list_journals(ctx(b)) == []
    assert gl.locked_through(ctx(b)) is None
    assert b.session.execute(select(PeriodLock)).scalars().all() == []
