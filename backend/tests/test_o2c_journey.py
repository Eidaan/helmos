"""The order's journey, from the customer's email to the money, as a person sees it: every step
names the one thing to do next, and the last one closes the order."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal as D

import pytest

from helmos.agents import Trigger, matching, run_agent
from helmos.kernel import inbox
from helmos.modules.conn.models import BankLine
from helmos.modules.o2c import queries as Q
from helmos.modules.o2c.journey import journey

from .conftest import gstin

CO_GSTIN = gstin("27", "AASCS1122T")


@pytest.fixture
def shop(company, stock):
    """A company with a GST number and a buyer the e-invoice portal accepts."""
    from helmos.kernel.settings import update_overrides

    update_overrides(
        company.ctx("admin"),
        {"company": {"gstin": CO_GSTIN, "address": "Plot 14, Hadapsar, Pune 411013"}},
        "the seller's own GST number and address",
    )
    buyer = company.do(
        "admin",
        "o2c.create_customer",
        {
            "name": "Mansi Tea House",
            "gstin": gstin("27", "ABCFM2468T"),
            "email": "mansi@mansiteahouse.example",
            "billing_address": "Shop 3, Gokhale Road, Dadar, Mumbai 400028",
            "payment_terms_days": 15,
        },
    )
    return company, buyer["id"]


def look(company, kind, ident):
    import uuid

    return journey(company.ctx("finance_head"), kind, uuid.UUID(str(ident)))


def states(j):
    return {s["key"]: s["state"] for s in j["steps"]}


def deposit(company, narration, amount, day=None):
    day = day or date.today()
    st = company.do(
        "finance_head",
        "conn.import_bank_statement",
        {
            "filename": "today.csv",
            "content": f"Date,Narration,Withdrawal,Deposit\n{day:%d/%m/%Y},{narration},,{amount}\n",
        },
    )
    run_agent(company.ctx("finance_head"), "bank_reco", Trigger("manual"))
    return st


def test_one_order_from_email_to_money(shop):
    company, _ = shop
    res = run_agent(
        company.ctx("finance_head"),
        "order_intake",
        Trigger(
            "email",
            sender="mansi@mansiteahouse.example",
            subject="Order for the shop",
            text="Hi Eidaan,\nPlease send 10 packs of Assam tea 500 g.\nThanks,\nMansi",
        ),
    )
    so_id = next(d["result"]["result"]["id"] for d in res.decisions if d["command"] == "o2c.create_sales_order")
    assert Q.get_doc(company.ctx(), "sales_orders", so_id)["grand_total"] == D("2520")

    j = look(company, "sales_orders", so_id)
    assert j["next"]["action"] == "approve" and states(j)["confirmed"] == "now"
    inbox.approve(company.ctx("finance_head"), j["next"]["inbox_item_id"])

    j = look(company, "sales_orders", so_id)
    assert j["next"]["action"] == "deliver" and j["next"]["short"] == []
    dn = company.do("finance_head", "o2c.create_delivery", {"sales_order_id": so_id})
    company.do("finance_head", "o2c.submit_delivery", {"delivery_id": dn["id"]})

    # The goods are gone and not billed yet: their cost is counted before the sale.
    j = look(company, "sales_orders", so_id)
    assert j["next"]["action"] == "invoice"
    assert j["money"]["profit"] == D("-1500") and j["money"]["cost_before_sale"]

    inv = company.do("finance_head", "o2c.create_invoice", {"sales_order_id": so_id})
    j = look(company, "sales_orders", so_id)
    assert j["next"]["action"] == "post_invoice" and j["next"]["invoice_id"] == inv["id"]
    company.do("finance_head", "o2c.submit_invoice", {"invoice_id": inv["id"]})

    j = look(company, "invoices", inv["id"])
    assert j["order"]["id"] == so_id and j["next"]["action"] == "einvoice" and j["next"]["sandbox"]
    assert j["money"]["gst"] == D("120") and j["money"]["profit"] == D("900")
    company.do("finance_head", "gst.generate_irn", {"invoice_id": inv["id"]})

    j = look(company, "sales_orders", so_id)
    assert j["next"]["action"] == "collect" and j["money"]["owed"] == D("2520")
    number = Q.get_doc(company.ctx(), "invoices", inv["id"])["number"]
    st = deposit(company, f"NEFT CR-MANSI TEA HOUSE-{number}-UTR4411", "2520.00")

    j = look(company, "sales_orders", so_id)
    assert j["next"]["action"] == "approve_payment"
    out = inbox.approve(company.ctx("finance_head"), j["next"]["inbox_item_id"])
    assert out["outcome"]["result"]["bank_line_matched"] is True

    j = look(company, "sales_orders", so_id)
    assert j["finished"] and j["next"] is None and set(states(j).values()) == {"done"}
    assert j["money"]["received"] == D("2520") and j["money"]["profit"] == D("900")
    line = company.session.query(BankLine).filter(BankLine.statement_id == st["id"]).one()
    assert line.status == "matched"
    row = next(r for r in Q.list_docs(company.ctx(), "sales_orders") if r["id"] == so_id)
    assert row["stage"] == "done" and row["owed"] == 0


def _bill(company, customer, qty, day):
    inv = company.do(
        "admin",
        "o2c.create_invoice",
        {"customer_id": customer, "date": day.isoformat(), "lines": [{"sku": "TEA-500", "qty": str(qty)}]},
    )
    return inv["id"], company.do("admin", "o2c.submit_invoice", {"invoice_id": inv["id"]})["number"]


def test_a_deposit_settles_the_invoice_it_names_not_the_oldest(shop):
    company, buyer = shop
    old, _ = _bill(company, buyer, 20, date.today() - timedelta(days=40))
    new, number = _bill(company, buyer, 10, date.today())
    deposit(company, f"NEFT CR-MANSI TEA HOUSE-{number}-UTR1", "2520.00")
    j = look(company, "invoices", new)
    assert j["next"]["action"] in ("einvoice", "approve_payment")
    item = next(i for i in _open(company) if i.command == "o2c.record_payment")
    assert item.payload["allocations"] == [{"invoice_id": new, "amount": "2520.00"}]
    inbox.approve(company.ctx("finance_head"), item.id)
    assert Q.get_doc(company.ctx(), "invoices", new)["outstanding"] == 0
    assert Q.get_doc(company.ctx(), "invoices", old)["outstanding"] == D("5040")


def _open(company):
    from sqlalchemy import select

    from helmos.kernel.models import InboxItem

    return list(company.session.execute(select(InboxItem).where(InboxItem.status == "open")).scalars())


def test_a_deposit_naming_an_unpaid_invoice_is_not_matched_to_another_receipt(shop):
    company, buyer = shop
    first, _ = _bill(company, buyer, 10, date.today())
    second, number = _bill(company, buyer, 10, date.today())
    company.do(
        "finance_head",
        "o2c.record_payment",
        {
            "customer_id": buyer,
            "amount": "2520",
            "mode": "bank",
            "allocations": [{"invoice_id": first, "amount": "2520"}],
        },
    )
    st = deposit(company, f"NEFT CR-MANSI TEA HOUSE-{number}-UTR4412", "2520.00")

    # Matching on the Bank page leaves the line alone too, and the proposal says what to check.
    assert company.do("finance_head", "conn.auto_match_bank", {"statement_id": st["id"]})["matched"] == 0
    item = next(i for i in _open(company) if i.command == "o2c.record_payment")
    assert "check that this is not the same money" in item.summary
    inbox.approve(company.ctx("finance_head"), item.id)
    assert Q.get_doc(company.ctx(), "invoices", second)["outstanding"] == 0


def test_an_order_billed_first_still_has_goods_to_send(company, stock):
    so = company.do(
        "admin", "o2c.create_sales_order", {"customer_id": stock["c1"], "lines": [{"sku": "TEA-500", "qty": "5"}]}
    )
    company.do("admin", "o2c.submit_sales_order", {"sales_order_id": so["id"]})
    inv = company.do("admin", "o2c.create_invoice", {"sales_order_id": so["id"], "basis": "ordered"})
    company.do("admin", "o2c.submit_invoice", {"invoice_id": inv["id"]})
    assert Q.get_doc(company.ctx(), "sales_orders", so["id"])["status"] == "open"
    assert look(company, "sales_orders", so["id"])["next"]["action"] == "deliver"
    dn = company.do("admin", "o2c.create_delivery", {"sales_order_id": so["id"]})
    company.do("admin", "o2c.submit_delivery", {"delivery_id": dn["id"]})
    assert Q.get_doc(company.ctx(), "sales_orders", so["id"])["status"] == "completed"


def test_short_stock_is_said_before_the_delivery_fails(company, stock):
    so = company.do(
        "admin", "o2c.create_sales_order", {"customer_id": stock["c2"], "lines": [{"sku": "KETTLE-2L", "qty": "201"}]}
    )
    company.do("admin", "o2c.submit_sales_order", {"sales_order_id": so["id"]})
    nxt = look(company, "sales_orders", so["id"])["next"]
    assert nxt["action"] == "deliver" and nxt["short"][0]["have"] == D("200")
    assert "200" in nxt["why"] and "201" in nxt["why"]


def test_a_date_that_just_passed_is_not_moved_a_year_ahead():
    today = date(2026, 12, 23)
    assert matching.read_date("Deliver by 18 Dec.", today) == date(2026, 12, 18)
    assert matching.read_date("Deliver by 28 Dec.", today) == date(2026, 12, 28)
    assert matching.read_date("Deliver by 5 Jan.", today) == date(2027, 1, 5)
    assert matching.read_date("Deliver by 30 Dec.", date(2027, 1, 2)) == date(2026, 12, 30)


def test_an_email_asking_for_a_past_day_leaves_the_date_empty(shop):
    company, _ = shop
    gone = date.today() - timedelta(days=3)
    res = run_agent(
        company.ctx("finance_head"),
        "order_intake",
        Trigger(
            "email",
            sender="mansi@mansiteahouse.example",
            subject="Order",
            text=f"Please send 10 packs of Assam tea 500 g by {gone:%d %b}",
        ),
    )
    so_id = next(d["result"]["result"]["id"] for d in res.decisions if d["command"] == "o2c.create_sales_order")
    assert Q.get_doc(company.ctx(), "sales_orders", so_id)["delivery_date"] is None
    assert any("already passed" in str(i.evidence.get("delivery_date")) for i in _open(company))
