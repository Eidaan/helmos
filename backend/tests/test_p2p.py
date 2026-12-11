"""Procure-to-Pay: suppliers and their bank details, purchase orders, goods receipts, the
three-way match, bill posting with GST, reverse charge and TDS, MSME due dates, payments,
TDS deposits, cancellations and the purchasing agents."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal as D

import pytest
from sqlalchemy import select

from helmos.agents import Trigger, run_agent
from helmos.kernel import commands as bus
from helmos.kernel.errors import Forbidden, InvalidInput, InvalidState
from helmos.kernel.models import InboxItem
from helmos.modules.gst.models import InwardInvoice
from helmos.modules.ledger import service as gl
from helmos.modules.p2p import queries as BQ
from helmos.modules.p2p.models import PurchaseBill, PurchaseOrder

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


def acct(company, key: str) -> str:  # type: ignore[no-untyped-def]
    return ctx(company).config.coa.mapping[key]


def bal(company, key: str) -> D:  # type: ignore[no-untyped-def]
    code = acct(company, key)
    return gl.balances(ctx(company), codes=[code]).get(code, D("0"))


def set_bank(company, sid: str, last4: str = "4321", today=TODAY) -> dict:  # type: ignore[no-untyped-def,type-arg]
    return do(
        company,
        "finance_head",
        "p2p.set_supplier_bank",
        {
            "supplier_id": sid,
            "bank_name": "Kotak Mahindra Bank",
            "account_number": "91200045" + last4,
            "ifsc": "KKBK0000958",
            "reason": "Supplier onboarding",
            "confirmed_how": "Called the supplier on the number from their first order",
        },
        today,
        approvals=[fh2(company)],
    )


@pytest.fixture
def buyer(company, stock):  # type: ignore[no-untyped-def]
    """A trading company with an in-state goods supplier (bank on record, set long ago), an
    MSME supplier from Karnataka, and a consultant with an individual PAN and no GSTIN."""
    leaf = do(
        company,
        "admin",
        "p2p.create_supplier",
        {"name": "Assam Leaf Co", "gstin": gstin("27", "AAFCA5678Q"), "email": "bills@assamleaf.example"},
        date(2026, 1, 5),
    )
    set_bank(company, leaf["id"], today=date(2026, 1, 5))
    tin = do(
        company,
        "admin",
        "p2p.create_supplier",
        {
            "name": "Mysore Tinware",
            "gstin": gstin("29", "AAGFM2468L"),
            "payment_terms_days": 60,
            "udyam_no": "UDYAM-KR-03-0012345",
        },
        date(2026, 1, 5),
    )
    set_bank(company, tin["id"], "8765", today=date(2026, 1, 5))
    adv = do(
        company,
        "admin",
        "p2p.create_supplier",
        {
            "name": "Eidaan Consulting",
            "state_code": "27",
            "pan": "ABCPE1234F",
            "tds_section": "194J",
            "payment_terms_days": 15,
        },
    )
    return {"leaf": leaf["id"], "tin": tin["id"], "adv": adv["id"], **stock}


def order(company, supplier, lines, today=TODAY, who="admin", **extra):  # type: ignore[no-untyped-def]
    po = do(company, who, "p2p.create_purchase_order", {"supplier_id": supplier, "lines": lines, **extra}, today)
    do(company, who, "p2p.submit_purchase_order", {"po_id": po["id"]}, today)
    return po


def po_lines(company, po_id: str) -> list[dict]:  # type: ignore[type-arg]
    return BQ.order_detail(ctx(company), uuid.UUID(po_id))["lines"]


# ------------------------------------------------------------------ suppliers


def test_supplier_reads_pan_and_state_from_gstin_and_masks_bank(company, buyer) -> None:  # type: ignore[no-untyped-def]
    rows = {r["name"]: r for r in BQ.list_suppliers(ctx(company))}
    leaf = rows["Assam Leaf Co"]
    assert leaf["state_code"] == "27" and leaf["pan"] == "AAFCA5678Q"
    assert leaf["paid_to"] == "Kotak Mahindra Bank XXXX4321 (KKBK0000958)"
    assert rows["Mysore Tinware"]["msme"] is True
    # Bank details change only through their own command, never through an update.
    with pytest.raises(InvalidInput):
        do(company, "admin", "p2p.update_supplier", {"supplier_id": buyer["leaf"], "bank_account": "1234567890"})
    with pytest.raises(InvalidInput, match="PAN"):
        do(company, "admin", "p2p.update_supplier", {"supplier_id": buyer["leaf"], "pan": "ABCPE1234F"})


def test_bank_change_always_needs_a_finance_head(company, buyer) -> None:  # type: ignore[no-untyped-def]
    payload = {
        "supplier_id": buyer["leaf"],
        "bank_name": "HDFC Bank",
        "account_number": "50100022223333",
        "ifsc": "HDFC0001234",
        "reason": "Supplier wrote to say they moved banks",
        "confirmed_how": "Called their accounts head on the number we already had",
    }
    out = run(company, "admin", "p2p.set_supplier_bank", payload)
    assert out.status == "pending_approval" and "supplier_bank_change" in out.rules
    out = run(company, "finance_head", "p2p.set_supplier_bank", payload, approvals=[fh2(company)])
    assert out.status == "done" and out.result["now"].endswith("XXXX3333 (HDFC0001234)")
    assert "50100022223333" not in str(BQ.supplier_detail(ctx(company), uuid.UUID(buyer["leaf"])))


# ------------------------------------------------------------------ order to bill to payment


def test_order_receive_bill_pay(company, buyer) -> None:  # type: ignore[no-untyped-def]
    po = order(company, buyer["leaf"], [{"sku": "TEA-500", "qty": "100", "rate": "150"}], expected_date="2026-07-20")
    assert po["grand_total"] == "15750"  # 15,000 + 5% GST
    inv0, grni0 = bal(company, "inventory"), bal(company, "grni")

    grn = do(company, "admin", "p2p.receive_goods", {"po_id": po["id"], "lines": [{"sku": "TEA-500", "qty": "60"}]})
    assert grn["order_status"] == "partly_received"
    assert bal(company, "inventory") - inv0 == D("9000.00") and bal(company, "grni") - grni0 == D("-9000.00")
    with pytest.raises(InvalidInput, match="above the order"):
        do(company, "admin", "p2p.receive_goods", {"po_id": po["id"], "lines": [{"sku": "TEA-500", "qty": "41"}]})

    line = po_lines(company, po["id"])[0]
    bill = do(
        company,
        "accountant",
        "p2p.create_bill",
        {
            "supplier_id": buyer["leaf"],
            "po_id": po["id"],
            "supplier_invoice_no": "ALC/26-27/0412",
            "supplier_invoice_date": "2026-07-09",
            "stated_total": "9450",
            "lines": [{"po_line_id": line["id"], "qty": "60", "rate": "150"}],
        },
    )
    assert bill["match"] == "matched" and bill["grand_total"] == "9450" and bill["due_date"] == "2026-08-08"
    cgst0, pay0 = bal(company, "cgst_in"), bal(company, "payable")
    out = do(company, "accountant", "p2p.submit_bill", {"bill_id": bill["id"]})
    assert out["status"] == "unpaid"
    assert bal(company, "grni") == grni0  # cleared at the order rate
    assert bal(company, "cgst_in") - cgst0 == D("225.00")
    assert bal(company, "payable") - pay0 == D("-9450.00")
    reg = company.session.execute(select(InwardInvoice).where(InwardInvoice.reference == bill["number"])).scalar_one()
    assert reg.taxable == D("9000.00") and reg.cgst == D("225.00")

    with pytest.raises(InvalidState, match="already booked"):
        do(
            company,
            "accountant",
            "p2p.create_bill",
            {
                "supplier_id": buyer["leaf"],
                "supplier_invoice_no": "alc-26-27-0412",
                "supplier_invoice_date": "2026-07-09",
                "lines": [{"account": "6900", "rate": "100", "gst_rate": "18"}],
            },
        )

    pay = do(company, "accountant", "p2p.record_payment", {"supplier_id": buyer["leaf"], "amount": "9450"})
    assert pay["unallocated"] == "0" and pay["paid_to"].endswith("XXXX4321 (KKBK0000958)")
    assert bal(company, "payable") == pay0
    b = company.session.get(PurchaseBill, uuid.UUID(bill["id"]))
    assert b is not None and b.status == "paid"


def test_price_over_tolerance_waits_for_finance_head(company, buyer) -> None:  # type: ignore[no-untyped-def]
    po = order(company, buyer["tin"], [{"sku": "MUG-01", "qty": "200", "rate": "100"}])
    do(company, "admin", "p2p.receive_goods", {"po_id": po["id"], "lines": [{"sku": "MUG-01", "qty": "200"}]})
    bill = do(
        company,
        "accountant",
        "p2p.create_bill",
        {
            "supplier_id": buyer["tin"],
            "po_id": po["id"],
            "supplier_invoice_no": "MT-889",
            "supplier_invoice_date": "2026-07-10",
            "lines": [{"sku": "MUG-01", "qty": "200", "rate": "106"}],
        },
    )
    assert bill["match"] == "exceptions" and "6.0% above the order rate" in bill["exceptions"][0]
    out = run(company, "accountant", "p2p.submit_bill", {"bill_id": bill["id"]})
    assert out.status == "pending_approval" and "bill_match_exception" in out.rules
    pv0, igst0 = bal(company, "price_variance"), bal(company, "igst_in")
    out = run(company, "finance_head", "p2p.submit_bill", {"bill_id": bill["id"]}, approvals=[fh2(company)])
    assert out.status == "done"
    assert bal(company, "price_variance") - pv0 == D("1200.00")  # 200 x Rs 6
    assert bal(company, "igst_in") - igst0 == D("3816.00")  # inter-state: IGST 18% on 21,200
    po_row = company.session.get(PurchaseOrder, uuid.UUID(po["id"]))
    assert po_row is not None and po_row.status == "closed"


def test_msme_bill_is_due_within_45_days(company, buyer) -> None:  # type: ignore[no-untyped-def]
    po = order(company, buyer["tin"], [{"sku": "MUG-01", "qty": "10", "rate": "100"}])
    do(company, "admin", "p2p.receive_goods", {"po_id": po["id"], "lines": [{"sku": "MUG-01", "qty": "10"}]})
    bill = do(
        company,
        "accountant",
        "p2p.create_bill",
        {
            "supplier_id": buyer["tin"],
            "po_id": po["id"],
            "supplier_invoice_no": "MT-890",
            "supplier_invoice_date": "2026-07-08",
            "lines": [{"sku": "MUG-01", "qty": "10", "rate": "100"}],
        },
    )
    assert bill["due_date"] == "2026-08-24"  # 45 days from acceptance on 10 July, not 60 days of terms


def test_services_bill_tds_and_bill_without_order(company, buyer) -> None:  # type: ignore[no-untyped-def]
    bill = do(
        company,
        "accountant",
        "p2p.create_bill",
        {
            "supplier_id": buyer["adv"],
            "supplier_invoice_no": "EC-07",
            "supplier_invoice_date": "2026-07-05",
            "lines": [{"account": "6600", "description": "Inventory audit", "rate": "60000", "gst_rate": "18"}],
        },
    )
    # No GSTIN, so no GST; 194J at 10% once the year goes over Rs 50,000.
    assert bill["grand_total"] == "60000" and bill["tds_amount"] == "6000.00" and bill["payable"] == "54000.00"
    out = run(company, "accountant", "p2p.submit_bill", {"bill_id": bill["id"]})
    assert out.status == "pending_approval" and "bill_without_order" in out.rules
    tds0 = bal(company, "tds_payable")
    do(company, "finance_head", "p2p.submit_bill", {"bill_id": bill["id"]}, approvals=[fh2(company)])
    assert bal(company, "tds_payable") - tds0 == D("-6000.00")
    assert bal(company, "payable") <= D("-54000.00")

    # Pay the TDS to the government; the bill can no longer be cancelled.
    dep = do(
        company,
        "finance_head",
        "p2p.deposit_tds",
        {"period": "2026-07", "challan": "0510032 07082026 00412", "date": "2026-08-06"},
        date(2026, 8, 6),
        approvals=[fh2(company)],
    )
    assert dep["amount"] == "6000.00" and dep["late"] is False and dep["by_section"] == {"194J": "6000.00"}
    assert bal(company, "tds_payable") == tds0
    with pytest.raises(InvalidState, match="paid to the government"):
        do(
            company,
            "finance_head",
            "p2p.cancel_bill",
            {"bill_id": bill["id"], "reason": "Duplicate entry"},
            approvals=[fh2(company)],
        )


def test_tds_catches_up_when_the_year_crosses_the_limit(company, buyer) -> None:  # type: ignore[no-untyped-def]
    do(company, "admin", "p2p.update_supplier", {"supplier_id": buyer["adv"], "tds_section": "194C"})

    def bill(no: str, amount: str) -> dict:  # type: ignore[type-arg]
        b = do(
            company,
            "accountant",
            "p2p.create_bill",
            {
                "supplier_id": buyer["adv"],
                "supplier_invoice_no": no,
                "supplier_invoice_date": "2026-07-01",
                "lines": [{"account": "6500", "rate": amount, "gst_rate": "0"}],
            },
        )
        do(company, "accountant", "p2p.submit_bill", {"bill_id": b["id"]})
        return b

    assert bill("T-1", "25000")["tds_amount"] == "0.00"  # under Rs 30,000 a bill and Rs 1,00,000 a year
    assert bill("T-2", "28000")["tds_amount"] == "0.00"
    third = bill("T-3", "48000")  # the year reaches 1,01,000: deduct on all of it at 1% (individual)
    assert third["tds_amount"] == "1010.00"


def test_reverse_charge_bill(company, buyer) -> None:  # type: ignore[no-untyped-def]
    bill = do(
        company,
        "accountant",
        "p2p.create_bill",
        {
            "supplier_id": buyer["adv"],
            "supplier_invoice_no": "EC-08",
            "supplier_invoice_date": "2026-07-06",
            "reverse_charge": True,
            "tds_section": "none",
            "lines": [{"account": "6600", "description": "Legal advice", "rate": "20000", "gst_rate": "18"}],
        },
    )
    assert bill["grand_total"] == "20000"  # the supplier is owed no tax
    rcm0, cgst0 = bal(company, "rcm_payable"), bal(company, "cgst_in")
    do(company, "accountant", "p2p.submit_bill", {"bill_id": bill["id"]})
    assert bal(company, "rcm_payable") - rcm0 == D("-3600.00")
    assert bal(company, "cgst_in") - cgst0 == D("1800.00")


def test_cancel_bill_reverses_and_reopens_the_order(company, buyer) -> None:  # type: ignore[no-untyped-def]
    po = order(company, buyer["leaf"], [{"sku": "KETTLE-2L", "qty": "5", "rate": "900"}])
    do(company, "admin", "p2p.receive_goods", {"po_id": po["id"], "lines": [{"sku": "KETTLE-2L", "qty": "5"}]})
    bill = do(
        company,
        "accountant",
        "p2p.create_bill",
        {
            "supplier_id": buyer["leaf"],
            "po_id": po["id"],
            "supplier_invoice_no": "ALC-501",
            "supplier_invoice_date": "2026-07-10",
            "lines": [{"sku": "KETTLE-2L", "qty": "5", "rate": "900"}],
        },
    )
    grni0 = bal(company, "grni")
    do(company, "accountant", "p2p.submit_bill", {"bill_id": bill["id"]})
    with pytest.raises(Forbidden):
        run(company, "accountant", "p2p.cancel_bill", {"bill_id": bill["id"], "reason": "Wrong invoice"})
    do(
        company,
        "finance_head",
        "p2p.cancel_bill",
        {"bill_id": bill["id"], "reason": "Wrong invoice"},
        approvals=[fh2(company)],
    )
    assert bal(company, "grni") == grni0
    assert po_lines(company, po["id"])[0]["billed_qty"] == D("0")
    assert (
        company.session.execute(select(InwardInvoice).where(InwardInvoice.reference == bill["number"])).first() is None
    )


def test_pay_bills_needs_bank_details_and_holds_after_a_change(company, buyer) -> None:  # type: ignore[no-untyped-def]
    b = do(
        company,
        "accountant",
        "p2p.create_bill",
        {
            "supplier_id": buyer["adv"],
            "supplier_invoice_no": "EC-09",
            "supplier_invoice_date": "2026-07-06",
            "tds_section": "none",
            "lines": [{"account": "6600", "rate": "8000", "gst_rate": "0"}],
        },
    )
    do(company, "accountant", "p2p.submit_bill", {"bill_id": b["id"]})
    with pytest.raises(InvalidState, match="no bank account"):
        do(company, "accountant", "p2p.pay_bills", {"bill_ids": [b["id"]]})
    set_bank(company, buyer["adv"], "1111")
    out = run(company, "accountant", "p2p.pay_bills", {"bill_ids": [b["id"]]})
    assert out.status == "pending_approval" and "payment_run" in out.rules  # bank changed today
    out = run(company, "accountant", "p2p.pay_bills", {"bill_ids": [b["id"]]}, date(2026, 8, 20))
    assert out.status == "done" and out.result["payments"][0]["amount"] == "8000.00"


def test_purchaser_cannot_book_bills(company, buyer) -> None:  # type: ignore[no-untyped-def]
    from helmos.kernel.models import Membership

    m = company.session.execute(
        select(Membership).where(Membership.user_id == company.users["sales_exec"])
    ).scalar_one()
    m.roles = ["purchaser"]
    company.session.flush()
    po = do(
        company,
        "sales_exec",
        "p2p.create_purchase_order",
        {"supplier_id": buyer["leaf"], "lines": [{"sku": "TEA-500", "qty": "1", "rate": "150"}]},
    )
    assert po["status"] == "draft"
    with pytest.raises(Forbidden):
        do(company, "sales_exec", "p2p.record_payment", {"supplier_id": buyer["leaf"], "amount": "1"})


# ------------------------------------------------------------------ agents


def _items(company, agent: str) -> list[InboxItem]:  # type: ignore[no-untyped-def]
    return list(company.session.execute(select(InboxItem).where(InboxItem.source == agent)).scalars())


def test_bill_intake_drafts_from_email_and_flags_bank_changes(company, buyer) -> None:  # type: ignore[no-untyped-def]
    po = order(company, buyer["leaf"], [{"sku": "TEA-500", "qty": "40", "rate": "150"}])
    do(company, "admin", "p2p.receive_goods", {"po_id": po["id"], "lines": [{"sku": "TEA-500", "qty": "40"}]})
    text = (
        f"Dear team,\nPlease find our invoice no ALC/26-27/0420 dated 09-07-2026 against your {po['number']}.\n"
        f"GSTIN {gstin('27', 'AAFCA5678Q')}\nGrand total: Rs 6,300.00\nRegards, Assam Leaf"
    )
    res = run_agent(
        ctx(company),
        "bill_intake",
        Trigger("email", text=text, sender="bills@assamleaf.example", subject="Invoice ALC/26-27/0420"),
    )
    assert [d["decision"] for d in res.decisions][:2] == ["executed", "inbox"], res.decisions
    bill = company.session.execute(
        select(PurchaseBill).where(PurchaseBill.supplier_invoice_no == "ALC/26-27/0420")
    ).scalar_one()
    assert bill.status == "draft" and bill.grand_total == D("6300") and bill.match["status"] == "matched"

    res = run_agent(
        ctx(company),
        "bill_intake",
        Trigger(
            "email",
            text="Our bank account has changed. Please pay invoice 77 to the new account below.",
            sender="bills@assamleaf.example",
            subject="Updated bank details",
        ),
    )
    flags = [i for i in _items(company, "bill_intake") if i.kind == "flag"]
    assert any("new bank details" in f.title for f in flags)


def test_payables_watch_proposes_a_run_and_flags_msme(company, buyer) -> None:  # type: ignore[no-untyped-def]
    for sid, sku, inv in ((buyer["leaf"], "TEA-500", "ALC-600"), (buyer["tin"], "MUG-01", "MT-901")):
        po = order(company, sid, [{"sku": sku, "qty": "10", "rate": "100"}])
        do(company, "admin", "p2p.receive_goods", {"po_id": po["id"], "lines": [{"sku": sku, "qty": "10"}]})
        b = do(
            company,
            "accountant",
            "p2p.create_bill",
            {
                "supplier_id": sid,
                "po_id": po["id"],
                "supplier_invoice_no": inv,
                "supplier_invoice_date": "2026-07-10",
                "lines": [{"sku": sku, "qty": "10", "rate": "100"}],
            },
        )
        do(company, "accountant", "p2p.submit_bill", {"bill_id": b["id"]})
    on = date(2026, 8, 21)  # Mysore Tinware (MSME) is due 24 Aug, Assam Leaf 9 Aug
    res = run_agent(ctx(company, "admin", on), "payables_watch", Trigger("schedule"))
    props = [i for i in _items(company, "payables_watch") if i.command == "p2p.pay_bills"]
    assert len(props) == 1 and len(props[0].payload["bill_ids"]) == 2, res.decisions
    flags = [i.title for i in _items(company, "payables_watch") if i.kind == "flag"]
    assert any("MSME" in t for t in flags)
    # A second run the same day proposes nothing new.
    run_agent(ctx(company, "admin", on), "payables_watch", Trigger("schedule"))
    assert len([i for i in _items(company, "payables_watch") if i.command == "p2p.pay_bills"]) == 1


def test_reorder_planner_drafts_a_purchase_order(company, buyer) -> None:  # type: ignore[no-untyped-def]
    do(company, "admin", "inv.set_item_stock", {"sku": "KETTLE-2L", "reorder_level": "500", "reorder_qty": "300"})
    order(company, buyer["leaf"], [{"sku": "KETTLE-2L", "qty": "5", "rate": "880"}])
    po = company.session.execute(select(PurchaseOrder).where(PurchaseOrder.status == "open")).scalars().first()
    assert po is not None
    po.status = "received"  # pretend it all arrived so it is no longer on order
    for ln in po.lines:
        ln.received_qty = ln.qty
    company.session.flush()
    run_agent(ctx(company), "reorder_planner", Trigger("schedule"))
    drafts = list(company.session.execute(select(PurchaseOrder).where(PurchaseOrder.status == "draft")).scalars())
    assert len(drafts) == 1 and drafts[0].lines[0].rate == D("880") and drafts[0].lines[0].qty == D("300")
