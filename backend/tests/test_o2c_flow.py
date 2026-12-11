from __future__ import annotations

from decimal import Decimal as D

import pytest
from sqlalchemy import select

from helmos.kernel import audit
from helmos.kernel.errors import Forbidden, InvalidInput, InvalidState
from helmos.kernel.models import InboxItem
from helmos.modules.ledger import service as gl
from helmos.modules.o2c import queries as Q


def test_full_order_to_cash_cycle(company, stock):
    so = company.do(
        "sales_exec",
        "o2c.create_sales_order",
        {
            "customer_id": stock["c1"],
            "lines": [{"sku": "TEA-500", "qty": "10"}, {"sku": "MUG-01", "qty": "4", "discount_pct": "5"}],
        },
    )
    assert so["number"].startswith("SO/")
    # intra-state: tea 2400 @5% -> 60+60; mug 4*199.50*0.95 = 758.10 @18% -> 68.23 + 68.23
    doc = Q.get_doc(company.ctx(), "sales_orders", so["id"])
    assert doc["subtotal"] == D("3158.10")
    assert doc["cgst"] == D("128.23") and doc["sgst"] == D("128.23") and doc["igst"] == 0
    assert doc["grand_total"] == D("3415")  # 3414.56 rounded
    assert doc["round_off"] == D("0.44")

    company.do("sales_exec", "o2c.submit_sales_order", {"sales_order_id": so["id"]})
    dn = company.do("sales_exec", "o2c.create_delivery", {"sales_order_id": so["id"]})
    company.do("sales_exec", "o2c.submit_delivery", {"delivery_id": dn["id"]})
    assert Q.get_doc(company.ctx(), "sales_orders", so["id"])["status"] == "delivered"

    inv = company.do("accountant", "o2c.create_invoice", {"sales_order_id": so["id"]})
    assert inv["number"].startswith("DRAFT-")
    posted = company.do("accountant", "o2c.submit_invoice", {"invoice_id": inv["id"]})
    assert posted["number"].startswith("SI/") and len(posted["number"]) <= 16
    assert Q.get_doc(company.ctx(), "sales_orders", so["id"])["status"] == "completed"

    tb = gl.trial_balance(company.ctx())
    assert tb["balanced"]
    by = {r["account"]: r for r in tb["rows"]}
    assert by["1300"]["debit"] == D("3415")
    assert by["4000"]["credit"] == D("3158.10")
    assert by["5900"]["credit"] == D("0.44")

    pay = company.do("accountant", "o2c.record_payment", {"customer_id": stock["c1"], "amount": "3000", "mode": "neft"})
    assert D(pay["allocated"]) == D("3000")
    i = Q.get_doc(company.ctx(), "invoices", inv["id"])
    assert i["status"] == "partly_paid" and i["outstanding"] == D("415")
    company.do("accountant", "o2c.record_payment", {"customer_id": stock["c1"], "amount": "500"})
    i = Q.get_doc(company.ctx(), "invoices", inv["id"])
    assert i["status"] == "paid" and i["outstanding"] == 0
    assert Q.list_payments(company.ctx())[0]["unallocated"] == D("85")
    assert gl.trial_balance(company.ctx())["balanced"]
    company.session.commit()  # deferred balance trigger runs here
    assert audit.verify(company.session)["ok"]


def test_inter_state_uses_igst(company, stock):
    so = company.do(
        "admin", "o2c.create_sales_order", {"customer_id": stock["c2"], "lines": [{"sku": "KETTLE-2L", "qty": "2"}]}
    )
    doc = Q.get_doc(company.ctx(), "sales_orders", so["id"])
    assert doc["igst"] == D("522.00") and doc["cgst"] == 0 and doc["place_of_supply"] == "29"


def test_permissions_are_enforced(company, stock):
    with pytest.raises(Forbidden):
        company.run("sales_exec", "o2c.record_payment", {"customer_id": stock["c1"], "amount": "10"})
    with pytest.raises(Forbidden):
        company.run("viewer", "o2c.create_customer", {"name": "X Co", "state_code": "27"})


def test_validation_errors(company, stock):
    with pytest.raises(InvalidInput):
        company.run("admin", "o2c.create_customer", {"name": "Bad GST", "gstin": "27AABCT1234D1Z0"})
    with pytest.raises(InvalidInput):
        company.run(
            "admin", "o2c.create_item", {"sku": "X1", "name": "Odd rate", "hsn": "1234", "rate": "1", "gst_rate": "7"}
        )
    with pytest.raises(InvalidInput):
        company.run(
            "admin", "o2c.create_customer", {"name": "Extra", "state_code": "27", "extra": {"segment": "alien"}}
        )
    ok = company.do(
        "admin", "o2c.create_customer", {"name": "Fielded", "state_code": "27", "extra": {"segment": "retail"}}
    )
    assert ok["number"].startswith("C")


def test_large_order_needs_finance_approval(company, stock):
    so = company.do(
        "sales_exec",
        "o2c.create_sales_order",
        {"customer_id": stock["c2"], "lines": [{"sku": "KETTLE-2L", "qty": "400"}]},
    )
    out = company.run("sales_exec", "o2c.submit_sales_order", {"sales_order_id": so["id"]})
    assert out.status == "pending_approval" and out.rules == ["large_sales_order"]
    from helmos.kernel import inbox

    item_id = out.inbox_item_id
    with pytest.raises(Forbidden):
        inbox.approve(company.ctx("sales_manager"), item_id)  # wrong role
    res = inbox.approve(company.ctx("finance_head"), item_id, note="ok, known customer")
    assert res["status"] == "approved" and res["outcome"]["status"] == "done"
    assert Q.get_doc(company.ctx(), "sales_orders", so["id"])["status"] == "open"


def test_maker_cannot_approve_own_request(company, stock):
    so = company.do(
        "finance_head",
        "o2c.create_sales_order",
        {"customer_id": stock["c2"], "lines": [{"sku": "KETTLE-2L", "qty": "400"}]},
    )
    out = company.run("finance_head", "o2c.submit_sales_order", {"sales_order_id": so["id"]})
    assert out.status == "pending_approval"
    from helmos.kernel import inbox

    with pytest.raises(Forbidden):
        inbox.approve(company.ctx("finance_head"), out.inbox_item_id)
    assert inbox.approve(company.ctx("finance_head_2"), out.inbox_item_id)["status"] == "approved"


def test_credit_limit_rule(company, stock):
    # credit limit 5,00,000; first order 2,50,000-ish posted as an invoice, second pushes over.
    so1 = company.do(
        "admin",
        "o2c.create_sales_order",
        {"customer_id": stock["c1"], "lines": [{"sku": "KETTLE-2L", "qty": "150", "rate": "1450"}]},
    )
    company.do("admin", "o2c.submit_sales_order", {"sales_order_id": so1["id"]})
    so2 = company.do(
        "sales_exec",
        "o2c.create_sales_order",
        {"customer_id": stock["c1"], "lines": [{"sku": "KETTLE-2L", "qty": "150"}]},
    )
    out = company.run("sales_exec", "o2c.submit_sales_order", {"sales_order_id": so2["id"]})
    assert out.status == "pending_approval" and "credit_limit_exceeded" in out.rules
    item = company.session.get(InboxItem, out.inbox_item_id)
    assert item.required_roles == ["finance_head"] and item.source_type == "rule"


def test_cancel_invoice_reverses_and_needs_approval(company, stock):
    inv = company.do(
        "accountant", "o2c.create_invoice", {"customer_id": stock["c2"], "lines": [{"sku": "MUG-01", "qty": "3"}]}
    )
    company.do("accountant", "o2c.submit_invoice", {"invoice_id": inv["id"]})
    out = company.run("accountant", "o2c.cancel_invoice", {"invoice_id": inv["id"], "reason": "wrong customer"})
    assert out.status == "pending_approval"
    from helmos.kernel import inbox

    res = inbox.approve(company.ctx("finance_head"), out.inbox_item_id)
    assert res["outcome"]["result"]["status"] == "cancelled"
    tb = gl.trial_balance(company.ctx())
    stock_accounts = {"1400", "2350"}  # the fixture's goods receipt, untouched by invoices
    assert all(r["debit"] == 0 and r["credit"] == 0 for r in tb["rows"] if r["account"] not in stock_accounts)


def test_cannot_overdeliver_or_double_submit(company, stock):
    so = company.do(
        "admin", "o2c.create_sales_order", {"customer_id": stock["c1"], "lines": [{"sku": "TEA-500", "qty": "5"}]}
    )
    with pytest.raises(InvalidState):
        company.run("admin", "o2c.create_delivery", {"sales_order_id": so["id"]})  # still draft
    company.do("admin", "o2c.submit_sales_order", {"sales_order_id": so["id"]})
    with pytest.raises(InvalidState):
        company.run("admin", "o2c.submit_sales_order", {"sales_order_id": so["id"]})
    line_id = Q.get_doc(company.ctx(), "sales_orders", so["id"])["lines"][0]["id"]
    with pytest.raises(InvalidInput):
        company.run(
            "admin", "o2c.create_delivery", {"sales_order_id": so["id"], "lines": [{"so_line_id": line_id, "qty": "6"}]}
        )
    dn = company.do(
        "admin", "o2c.create_delivery", {"sales_order_id": so["id"], "lines": [{"so_line_id": line_id, "qty": "2"}]}
    )
    company.do("admin", "o2c.submit_delivery", {"delivery_id": dn["id"]})
    assert Q.get_doc(company.ctx(), "sales_orders", so["id"])["status"] == "partly_delivered"


def test_quote_to_order(company, stock):
    q = company.do(
        "sales_exec",
        "o2c.create_quote",
        {"customer_id": stock["c1"], "lines": [{"sku": "MUG-01", "qty": "20", "discount_pct": "15"}]},
    )
    out = company.run("sales_exec", "o2c.send_quote", {"quote_id": q["id"]})
    assert out.status == "pending_approval" and out.rules == ["deep_discount"]
    from helmos.kernel import inbox

    inbox.approve(company.ctx("sales_manager"), out.inbox_item_id)
    acc = company.do("sales_exec", "o2c.accept_quote", {"quote_id": q["id"]})
    so = Q.get_doc(company.ctx(), "sales_orders", acc["sales_order_id"])
    assert so["source"] == "quote" and so["grand_total"] == D(q["grand_total"])
    outbox = Q.outbox(company.ctx())
    assert outbox and outbox[0]["to"] == "accounts@konkan.example"


def test_ageing_buckets(company, stock):
    from datetime import date, timedelta

    old = (date.today() - timedelta(days=75)).isoformat()
    inv = company.do(
        "accountant",
        "o2c.create_invoice",
        {"customer_id": stock["c2"], "date": old, "lines": [{"sku": "MUG-01", "qty": "10"}]},
    )
    company.do("accountant", "o2c.submit_invoice", {"invoice_id": inv["id"]})
    rep = Q.ageing(company.ctx())
    # 15-day terms: due 60 days ago
    assert rep["rows"][0]["31-60"] == D("2354")  # 1995 + 18% IGST 359.10 = 2354.10 -> 2354


def test_audit_chain_detects_tampering(company, stock):
    company.session.commit()
    assert audit.verify(company.session)["ok"]
    from sqlalchemy import text

    with pytest.raises(Exception, match="append-only"):
        company.session.execute(text("UPDATE audit_events SET command = 'x'"))
    company.session.rollback()


def test_rls_isolates_tenants(make_company):
    a = make_company()
    b = make_company()
    a.do("admin", "o2c.create_customer", {"name": "Only In A", "state_code": "27"})
    a.session.commit()
    assert [c["name"] for c in Q.list_customers(b.ctx())] == []
    from helmos.modules.o2c.models import Customer

    # Even a raw query without a tenant filter cannot see another tenant's rows.
    assert b.session.execute(select(Customer)).scalars().all() == []
    # And a write that names another tenant is refused by the policy.
    from sqlalchemy.exc import ProgrammingError

    with pytest.raises(ProgrammingError):
        b.session.add(Customer(tenant_id=a.tenant_id, code="X", name="Smuggled", state_code="27"))
        b.session.flush()
    b.session.rollback()
