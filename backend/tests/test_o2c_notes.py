"""Sales depth: freight and packing, credit notes, debit notes, advances and clearing, document flow."""

from __future__ import annotations

from datetime import date
from decimal import Decimal as D

import pytest
from sqlalchemy import select

from helmos.kernel import commands as bus
from helmos.kernel.errors import InvalidInput, InvalidState
from helmos.modules.gl import queries as GQ
from helmos.modules.gst import queries as GSTQ
from helmos.modules.inv import service as inv_svc
from helmos.modules.ledger import service as gl
from helmos.modules.o2c import queries as Q
from helmos.modules.o2c.commands import exposure
from helmos.modules.o2c.models import Item


def _tb(company) -> dict[str, dict]:  # type: ignore[no-untyped-def,type-arg]
    tb = gl.trial_balance(company.ctx())
    assert tb["balanced"]
    return {r["account"]: r for r in tb["rows"]}


def _invoice(company, customer, lines, charges=None):  # type: ignore[no-untyped-def]
    payload = {"customer_id": customer, "lines": lines}
    if charges:
        payload["charges"] = charges
    inv = company.do("accountant", "o2c.create_invoice", payload)
    company.do("accountant", "o2c.submit_invoice", {"invoice_id": inv["id"]})
    return Q.get_doc(company.ctx(), "invoices", inv["id"])


def _on_hand(company, sku: str) -> D:  # type: ignore[no-untyped-def]
    ctx = company.ctx()
    it = ctx.session.execute(select(Item).where(Item.sku == sku)).scalar_one()
    return inv_svc.available(ctx, it, inv_svc.warehouse(ctx, None))


def test_freight_is_split_across_rates_and_posted_to_its_own_income(company, stock):
    doc = _invoice(
        company,
        stock["c1"],
        [{"sku": "TEA-500", "qty": "10"}, {"sku": "MUG-01", "qty": "10"}],
        charges=[{"kind": "freight", "amount": "500"}],
    )
    # goods: tea 2400 @5%, mug 1995 @18%; freight follows the goods 2400:1995
    charges = {D(c["gst_rate"]): c for c in doc["charges"]}
    assert set(charges) == {D("5"), D("18")}
    assert sum(D(c["taxable"]) for c in doc["charges"]) == D("500")
    assert D(charges[D("5")]["taxable"]) == D("273.04")
    assert D(doc["subtotal"]) == D("4895")
    tax = D(doc["cgst"]) + D(doc["sgst"]) + D(doc["igst"])
    line_tax = sum(D(x["cgst"]) + D(x["sgst"]) for x in doc["lines"]) + sum(
        D(c["cgst"]) + D(c["sgst"]) for c in doc["charges"]
    )
    assert tax == line_tax
    by = _tb(company)
    assert by["4000"]["credit"] == D("4395")
    assert by["4200"]["credit"] == D("500")


def test_return_credit_note_reverses_sale_and_takes_stock_back_at_cost(company, stock):
    before = _on_hand(company, "TEA-500")
    inv = _invoice(company, stock["c1"], [{"sku": "TEA-500", "qty": "10"}])
    assert inv["grand_total"] == D("2520")
    assert _on_hand(company, "TEA-500") == before - 10

    line = inv["lines"][0]
    cn = company.do(
        "accountant",
        "o2c.create_credit_note",
        {
            "invoice_id": inv["id"],
            "reason": "return",
            "restock": True,
            "lines": [{"invoice_line_id": line["id"], "qty": "4"}],
        },
    )
    out = company.do("accountant", "o2c.submit_credit_note", {"credit_note_id": cn["id"]})
    assert out["number"].startswith("SCN/")
    note = Q.get_doc(company.ctx(), "credit_notes", cn["id"])
    assert note["subtotal"] == D("960") and note["grand_total"] == D("1008")
    assert note["status"] == "applied" and note["unapplied"] == 0

    by = _tb(company)
    assert by["4050"]["debit"] == D("960")
    # returned at the cost it left at (150), not at today's average
    opening = D("150000") + D("110000") + D("180000")
    assert by["1400"]["debit"] == opening - 6 * D("150")
    assert _on_hand(company, "TEA-500") == before - 6

    after = Q.get_doc(company.ctx(), "invoices", inv["id"])
    assert after["outstanding"] == D("1512") and after["status"] == "partly_paid"
    assert after["lines"][0]["returned_qty"] == D("4")

    with pytest.raises(InvalidInput):
        company.run(
            "accountant",
            "o2c.create_credit_note",
            {"invoice_id": inv["id"], "reason": "return", "lines": [{"invoice_line_id": line["id"], "qty": "7"}]},
        )
    approver = bus.Approval(str(company.users["finance_head_2"]), "Second Finance", ["finance_head"])
    with pytest.raises(InvalidState, match="notes against it"):
        company.run(
            "accountant",
            "o2c.cancel_invoice",
            {"invoice_id": inv["id"], "reason": "wrong customer"},
            approvals=[approver],
        )
    with pytest.raises(InvalidState):
        company.run("accountant", "o2c.cancel_credit_note", {"credit_note_id": cn["id"], "reason": "oops"})


def test_price_credit_note_moves_no_stock(company, stock):
    inv = _invoice(company, stock["c2"], [{"sku": "KETTLE-2L", "qty": "2"}])
    before = _on_hand(company, "KETTLE-2L")
    line = inv["lines"][0]
    with pytest.raises(InvalidInput):
        company.run(
            "accountant",
            "o2c.create_credit_note",
            {
                "invoice_id": inv["id"],
                "reason": "price",
                "restock": True,
                "lines": [{"invoice_line_id": line["id"], "qty": "2", "rate": "50"}],
            },
        )
    cn = company.do(
        "accountant",
        "o2c.create_credit_note",
        {
            "invoice_id": inv["id"],
            "reason": "price",
            "lines": [{"invoice_line_id": line["id"], "qty": "2", "rate": "50"}],
        },
    )
    company.do("accountant", "o2c.submit_credit_note", {"credit_note_id": cn["id"]})
    note = Q.get_doc(company.ctx(), "credit_notes", cn["id"])
    assert note["subtotal"] == D("100") and note["igst"] == D("18") and note["cgst"] == 0
    assert _on_hand(company, "KETTLE-2L") == before
    by = _tb(company)
    assert by["2220"]["credit"] == D("522") - D("18")


def test_credit_note_after_the_gst_deadline_is_refused(company, stock):
    inv = _invoice(company, stock["c1"], [{"sku": "TEA-500", "qty": "1"}])
    inv_date = date.fromisoformat(str(inv["date"]))
    fy_end = date(inv_date.year + (1 if inv_date.month >= 4 else 0), 3, 31)
    late = date(fy_end.year, 12, 1)
    with pytest.raises(InvalidState):
        company.run(
            "accountant",
            "o2c.create_credit_note",
            {
                "invoice_id": inv["id"],
                "reason": "price",
                "date": late.isoformat(),
                "lines": [{"invoice_line_id": inv["lines"][0]["id"], "qty": "1", "rate": "10"}],
            },
        )


def test_debit_note_is_numbered_and_posted_without_stock(company, stock):
    inv = _invoice(company, stock["c1"], [{"sku": "MUG-01", "qty": "10"}])
    before = _on_hand(company, "MUG-01")
    dn = company.do(
        "accountant",
        "o2c.create_debit_note",
        {
            "invoice_id": inv["id"],
            "reason": "price",
            "lines": [{"invoice_line_id": inv["lines"][0]["id"], "qty": "10", "rate": "10"}],
            "charges": [{"kind": "packing", "amount": "50"}],
        },
    )
    out = company.do("accountant", "o2c.submit_invoice", {"invoice_id": dn["id"]})
    assert out["number"].startswith("SDN/")
    doc = Q.get_doc(company.ctx(), "invoices", dn["id"])
    assert doc["doc_kind"] == "debit_note" and doc["against_invoice"]["id"] == inv["id"]
    assert doc["subtotal"] == D("150")
    assert _on_hand(company, "MUG-01") == before
    by = _tb(company)
    assert by["4000"]["credit"] == D("1995") + D("100")
    assert by["4200"]["credit"] == D("50")


def test_advance_on_account_then_cleared_against_an_invoice(company, stock):
    pay = company.do(
        "accountant",
        "o2c.record_payment",
        {"customer_id": stock["c1"], "amount": "1000", "mode": "neft", "on_account": True},
    )
    inv = _invoice(company, stock["c1"], [{"sku": "TEA-500", "qty": "10"}])
    assert inv["outstanding"] == D("2520")
    ctx = company.ctx()
    import uuid

    cid = uuid.UUID(stock["c1"])
    assert exposure(ctx, cid) == D("1520")
    cust = Q.get_customer(ctx, cid)
    assert cust["unapplied_credit"] == D("1000")

    company.do("accountant", "o2c.apply_credit", {"customer_id": stock["c1"], "payment_id": pay["id"]})
    after = Q.get_doc(company.ctx(), "invoices", inv["id"])
    assert after["outstanding"] == D("1520")
    assert Q.get_customer(company.ctx(), cid)["unapplied_credit"] == 0
    _tb(company)
    with pytest.raises(InvalidInput):
        company.run("accountant", "o2c.apply_credit", {"customer_id": stock["c1"], "payment_id": pay["id"]})


def test_document_flow_and_journals_follow_the_chain(company, stock):
    so = company.do(
        "sales_exec", "o2c.create_sales_order", {"customer_id": stock["c1"], "lines": [{"sku": "TEA-500", "qty": "5"}]}
    )
    company.do("sales_exec", "o2c.submit_sales_order", {"sales_order_id": so["id"]})
    dn = company.do("sales_exec", "o2c.create_delivery", {"sales_order_id": so["id"]})
    company.do("sales_exec", "o2c.submit_delivery", {"delivery_id": dn["id"]})
    inv = company.do("accountant", "o2c.create_invoice", {"sales_order_id": so["id"]})
    company.do("accountant", "o2c.submit_invoice", {"invoice_id": inv["id"]})
    line = Q.get_doc(company.ctx(), "invoices", inv["id"])["lines"][0]
    cn = company.do(
        "accountant",
        "o2c.create_credit_note",
        {
            "invoice_id": inv["id"],
            "reason": "return",
            "restock": True,
            "lines": [{"invoice_line_id": line["id"], "qty": "1"}],
        },
    )
    company.do("accountant", "o2c.submit_credit_note", {"credit_note_id": cn["id"]})

    import uuid

    flow = Q.document_flow(company.ctx(), "credit_notes", uuid.UUID(cn["id"]))
    kinds = [n["kind"] for n in flow["nodes"]]
    assert kinds[:3] == ["sales_orders", "deliveries", "invoices"]
    assert "credit_notes" in kinds
    current = [n for n in flow["nodes"] if n["current"]]
    assert len(current) == 1 and current[0]["id"] == cn["id"]
    inv_node = next(n for n in flow["nodes"] if n["kind"] == "invoices")
    assert inv_node["journals"] and inv_node["journals"][0]["source_type"] == "invoice"

    js = GQ.journals_for(company.ctx(), [cn["id"]])
    assert {j["source_type"] for j in js} == {"credit_note", "credit_note_cost"}
    for j in js:
        assert sum(D(x["debit"]) for x in j["lines"]) == sum(D(x["credit"]) for x in j["lines"])


def test_gstr1_reports_notes_and_ties_to_the_ledger(company, stock):
    inv = _invoice(
        company,
        stock["c1"],
        [{"sku": "TEA-500", "qty": "10"}, {"sku": "MUG-01", "qty": "2"}],
        charges=[{"kind": "freight", "amount": "200"}],
    )
    cn = company.do(
        "accountant",
        "o2c.create_credit_note",
        {
            "invoice_id": inv["id"],
            "reason": "return",
            "lines": [{"invoice_line_id": inv["lines"][0]["id"], "qty": "2"}],
        },
    )
    company.do("accountant", "o2c.submit_credit_note", {"credit_note_id": cn["id"]})
    dn = company.do(
        "accountant",
        "o2c.create_debit_note",
        {"invoice_id": inv["id"], "reason": "charges", "charges": [{"kind": "insurance", "amount": "100"}]},
    )
    company.do("accountant", "o2c.submit_invoice", {"invoice_id": dn["id"]})

    period = date.today().strftime("%Y-%m")
    r = GSTQ.gstr1(company.ctx(), period)
    assert r["check"]["difference"] == 0
    j = r["json"]
    assert len(j["b2b"]) == 1 and len(j["b2b"][0]["inv"]) == 1
    notes = j["cdnr"][0]["nt"]
    assert sorted(n["ntty"] for n in notes) == ["C", "D"]
    assert r["sections"]["cdnr"]["count"] == 2
    assert r["sections"]["cdnr"]["taxable"] == D("100") - D("480")
    hsn_tea = next(h for h in j["hsn"]["hsn_b2b"] if h["hsn_sc"] == "0902")
    assert hsn_tea["qty"] == 8.0
    assert {d["doc_num"] for d in j["doc_issue"]["doc_det"]} == {1, 4, 5}

    assert GQ.receivables_check(company.ctx())["difference"] == 0
    assert GQ.output_gst_check(company.ctx())["difference"] == 0
    s = GQ.gst_summary(company.ctx(), date.today().replace(day=1), date.today())
    total = sum(x["taxable"] for x in s["supplies"])
    assert total == D("2400") + D("399") + D("200") + D("100") - D("480")
