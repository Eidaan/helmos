"""India compliance: refunds to customers and from suppliers, credit note e-invoices, e-way bills,
reverse-charge tax paid in cash and the GSTR-3B summary. Every posting must keep the books
balanced and the receivables and payables control accounts agreeing with their ledgers."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D

import pytest

from helmos.kernel import commands as bus
from helmos.kernel.errors import InvalidInput, InvalidState
from helmos.modules.gl import queries as GQ
from helmos.modules.gst import einvoice as ei
from helmos.modules.gst import eway
from helmos.modules.gst import queries as GSTQ
from helmos.modules.ledger import service as gl
from helmos.modules.o2c import queries as Q
from helmos.modules.o2c.models import CreditNote
from helmos.modules.p2p import queries as BQ
from helmos.modules.p2p.models import SupplierDebitNote

from . import test_p2p as P
from .test_gst import CO_GSTIN, T, ctx, do, fh2, gst_co, invoice, run  # noqa: F401  (gst_co is a fixture)
from .test_p2p import buyer  # noqa: F401  (a fixture)


def books_ok(company) -> None:  # type: ignore[no-untyped-def]
    c = company.ctx()
    assert gl.trial_balance(c)["balanced"]
    assert GQ.receivables_check(c)["difference"] == 0
    assert GQ.payables_check(c)["difference"] == 0


# ------------------------------------------------------------------ customer refunds


def test_refund_an_advance_needs_a_finance_head_above_the_limit(company, stock) -> None:  # type: ignore[no-untyped-def]
    pay = company.do(
        "accountant",
        "o2c.record_payment",
        {"customer_id": stock["c1"], "amount": "40000", "mode": "neft", "on_account": True},
    )
    bank0 = gl.balances(company.ctx(), codes=["1200"]).get("1200", D("0"))
    body = {
        "customer_id": stock["c1"],
        "payment_id": pay["id"],
        "amount": "30000",
        "reason": "Order called off",
        "reference": "UTR998877",
    }
    out = company.run("accountant", "o2c.refund_customer", body)
    assert out.status == "pending_approval" and out.rules == ["large_customer_refund"]
    done = bus.execute(company.ctx("accountant"), "o2c.refund_customer", body, approvals=[fh2(company)])
    assert done.status == "done" and done.result["number"].startswith("CRF/")
    assert D(done.result["left"]) == D("10000")
    assert gl.balances(company.ctx(), codes=["1200"]).get("1200", D("0")) - bank0 == D("-30000")
    books_ok(company)
    with pytest.raises(InvalidInput, match="10,000"):
        company.run("accountant", "o2c.refund_customer", {**body, "amount": "10000.01"})
    cust = Q.get_customer(company.ctx(), uuid.UUID(stock["c1"]))
    assert cust["unapplied_credit"] == D("10000")
    assert cust["refunds"][0]["amount"] == D("30000") and cust["refunds"][0]["source_kind"] == "payment"


def test_refund_the_credit_left_on_a_credit_note(company, stock) -> None:  # type: ignore[no-untyped-def]
    inv = company.do(
        "accountant", "o2c.create_invoice", {"customer_id": stock["c1"], "lines": [{"sku": "TEA-500", "qty": "10"}]}
    )
    company.do("accountant", "o2c.submit_invoice", {"invoice_id": inv["id"]})
    company.do(
        "accountant",
        "o2c.record_payment",
        {
            "customer_id": stock["c1"],
            "amount": "2520",
            "mode": "neft",
            "allocations": [{"invoice_id": inv["id"], "amount": "2520"}],
        },
    )
    line = Q.get_doc(company.ctx(), "invoices", inv["id"])["lines"][0]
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
    company.do("accountant", "o2c.submit_credit_note", {"credit_note_id": cn["id"]})
    credits = {r["kind"]: r for r in Q.open_credit_rows(company.ctx(), uuid.UUID(stock["c1"]))}
    assert credits["credit_note"]["refundable"] == D("1008")
    body = {"customer_id": stock["c1"], "credit_note_id": cn["id"], "reason": "Customer wants money back"}
    out = company.do("accountant", "o2c.refund_customer", {**body, "amount": "1008"})
    assert D(out["left"]) == 0
    assert company.session.get(CreditNote, uuid.UUID(cn["id"])).status == "applied"
    books_ok(company)
    with pytest.raises(InvalidState):
        company.run("accountant", "o2c.refund_customer", {**body, "amount": "1"})


def test_tds_withheld_on_a_receipt_cannot_be_refunded(company, stock) -> None:  # type: ignore[no-untyped-def]
    pay = company.do(
        "accountant",
        "o2c.record_payment",
        {
            "customer_id": stock["c1"],
            "amount": "9800",
            "tds_amount": "200",
            "tds_section": "194Q",
            "mode": "neft",
            "on_account": True,
        },
    )
    rows = {r["kind"]: r for r in Q.open_credit_rows(company.ctx(), uuid.UUID(stock["c1"]))}
    assert D(pay["unallocated"]) == D("10000") and rows["payment"]["refundable"] == D("9800")
    with pytest.raises(InvalidInput):
        company.run(
            "accountant",
            "o2c.refund_customer",
            {
                "customer_id": stock["c1"],
                "payment_id": pay["id"],
                "amount": "9800.01",
                "reason": "Too much",
            },
        )


# ------------------------------------------------------------------ supplier refunds


def test_supplier_pays_back_an_advance_and_a_debit_note(company, buyer) -> None:  # type: ignore[no-untyped-def]  # noqa: F811
    adv = P.do(
        company,
        "accountant",
        "p2p.record_payment",
        {"supplier_id": buyer["leaf"], "amount": "5000", "on_account": True, "reference": "Advance"},
    )
    bank0 = P.bal(company, "bank")
    out = P.do(
        company,
        "accountant",
        "p2p.record_supplier_refund",
        {
            "source": "payment",
            "source_id": adv["id"],
            "amount": "3000",
            "reason": "Order cut short",
            "reference": "UTR1",
        },
    )
    assert out["number"].startswith("SRF/") and D(out["left"]) == D("2000")
    assert P.bal(company, "bank") - bank0 == D("3000")
    with pytest.raises(InvalidInput):
        P.do(
            company,
            "accountant",
            "p2p.record_supplier_refund",
            {"source": "payment", "source_id": adv["id"], "amount": "2000.01", "reason": "Too much"},
        )

    b = P.do(
        company,
        "accountant",
        "p2p.create_bill",
        {
            "supplier_id": buyer["leaf"],
            "supplier_invoice_no": "ALC/88",
            "supplier_invoice_date": "2026-07-09",
            "lines": [{"account": "6900", "description": "Packing", "rate": "10000", "gst_rate": "18"}],
        },
    )
    P.do(company, "accountant", "p2p.submit_bill", {"bill_id": b["id"]})
    P.do(
        company,
        "accountant",
        "p2p.record_payment",
        {"supplier_id": buyer["leaf"], "amount": "11800", "allocations": [{"bill_id": b["id"], "amount": "11800"}]},
    )
    line = BQ.bill_detail(P.ctx(company), uuid.UUID(b["id"]))["lines"][0]
    note = P.do(
        company,
        "accountant",
        "p2p.raise_debit_note",
        {"bill_id": b["id"], "reason": "discount", "lines": [{"bill_line_id": line["id"], "qty": "1", "rate": "1000"}]},
    )
    assert D(note["unapplied"]) == D("1180")
    out = P.do(
        company,
        "accountant",
        "p2p.record_supplier_refund",
        {"source": "debit_note", "source_id": note["id"], "amount": "1180", "reason": "Discount paid back"},
    )
    assert D(out["left"]) == 0
    assert company.session.get(SupplierDebitNote, uuid.UUID(note["id"])).status == "applied"
    books_ok(company)
    refunds = BQ.supplier_detail(P.ctx(company), uuid.UUID(buyer["leaf"]))["refunds"]
    assert {r["source_kind"] for r in refunds} == {"payment", "debit_note"}


# ------------------------------------------------------------------ credit note e-invoice


def test_credit_note_is_reported_as_crn_naming_the_invoice(company, gst_co) -> None:  # type: ignore[no-untyped-def]  # noqa: F811
    on = T - timedelta(days=1)
    inv = invoice(company, gst_co["c2"], on, [{"sku": "KETTLE-2L", "qty": "4"}])
    do(company, "accountant", "gst.generate_irn", {"invoice_id": inv["id"]})
    line = Q.get_doc(company.ctx(), "invoices", inv["id"])["lines"][0]
    cn = do(
        company,
        "accountant",
        "o2c.create_credit_note",
        {
            "invoice_id": inv["id"],
            "reason": "return",
            "restock": True,
            "lines": [{"invoice_line_id": line["id"], "qty": "1"}],
        },
    )
    do(company, "accountant", "o2c.submit_credit_note", {"credit_note_id": cn["id"]})
    prep = do(company, "accountant", "gst.prepare_credit_note_einvoice", {"credit_note_id": cn["id"]})
    assert prep["status"] == "ready", prep
    out = do(company, "accountant", "gst.generate_credit_note_irn", {"credit_note_id": cn["id"]})
    detail = GSTQ.einvoice_detail(company.ctx(), uuid.UUID(cn["id"]))
    p = detail["payload"]
    assert p["DocDtls"]["Typ"] == "CRN"
    assert p["RefDtls"]["PrecDocDtls"][0]["InvNo"] == inv["number"]
    assert out["irn"] == ei.irn(CO_GSTIN, ei.fy_label(T), "CRN", detail["number"])
    assert detail["kind"] == "credit_note" and detail["against"]["number"] == inv["number"]
    assert detail["cancel_until"] is None
    rows = {r["number"]: r for r in GSTQ.einvoices(company.ctx())["invoices"]}
    assert rows[detail["number"]]["kind"] == "credit_note" and rows[detail["number"]]["status"] == "generated"
    assert rows[inv["number"]]["kind"] == "invoice"


# ------------------------------------------------------------------ e-way bills


def _big_invoice(company, gst_co):  # type: ignore[no-untyped-def]  # noqa: F811
    return invoice(company, gst_co["c2"], T, [{"sku": "KETTLE-2L", "qty": "40"}])  # 58,000 + 18%


def _ist_midnight(day: date) -> datetime:
    return datetime(day.year, day.month, day.day, 18, 29, 59, tzinfo=UTC)  # 23:59:59 IST


def test_validity_is_a_day_per_200_km_ending_at_midnight() -> None:
    start = datetime(2026, 12, 18, 4, 30, tzinfo=UTC)  # 10 AM IST
    assert eway.valid_until(start, 150, 200) == _ist_midnight(date(2026, 12, 19))
    assert eway.valid_until(start, 200, 200) == _ist_midnight(date(2026, 12, 19))
    assert eway.valid_until(start, 201, 200) == _ist_midnight(date(2026, 12, 20))
    late = datetime(2026, 12, 18, 19, 0, tzinfo=UTC)  # 00:30 IST on the 19th
    assert eway.valid_until(late, 450, 200) == _ist_midnight(date(2026, 12, 22))


def test_eway_bill_with_vehicle_runs_and_blocks_invoice_cancel(company, gst_co) -> None:  # type: ignore[no-untyped-def]  # noqa: F811
    inv = _big_invoice(company, gst_co)
    doc = Q.get_doc(company.ctx(), "invoices", inv["id"])
    assert doc["eway_required"] is True and doc["eway_bill"] is None
    listed = eway.eway_bills(ctx(company))
    assert inv["number"] in {r["number"] for r in listed["pending"]}

    body = {
        "invoice_id": inv["id"],
        "distance_km": 150,
        "vehicle_no": "mh 12 ab 1234",
        "from_place": "Pune",
        "to_place": "Bengaluru",
        "to_pincode": "560025",
    }
    out = do(company, "accountant", "gst.generate_eway_bill", body)
    assert out["status"] == "active" and out["required"] is True and len(out["number"]) == 12
    assert out["vehicle_no"] == "MH12AB1234"
    assert datetime.fromisoformat(str(out["valid_until"])) == _ist_midnight(T + timedelta(days=1))
    with pytest.raises(InvalidState, match="already has"):
        run(company, "accountant", "gst.generate_eway_bill", body)
    with pytest.raises(InvalidState, match="cancel the e-way bill first"):
        run(
            company,
            "accountant",
            "o2c.cancel_invoice",
            {"invoice_id": inv["id"], "reason": "Wrong"},
            approvals=[fh2(company)],
        )

    bid = out["id"]
    # Vehicle broke down on the way: a new one goes on, the old one stays in the history.
    do(
        company,
        "accountant",
        "gst.update_eway_vehicle",
        {"eway_bill_id": bid, "vehicle_no": "KA01CD5678", "reason": "breakdown", "place": "Kolhapur"},
        hour=14,
    )
    d = eway.eway_detail(ctx(company), uuid.UUID(bid))
    assert [v["vehicle_no"] for v in d["vehicles"]] == ["MH12AB1234", "KA01CD5678"]
    assert d["payload"]["vehicleNo"] == "KA01CD5678" and d["payload"]["transDistance"] == "150"

    ext = {"eway_bill_id": bid, "remaining_km": 100, "place": "Hubli", "reason": "accident"}
    with pytest.raises(InvalidState, match="window opens"):
        run(company, "accountant", "gst.extend_eway_bill", ext, on=T + timedelta(days=1), hour=9)
    out = do(company, "accountant", "gst.extend_eway_bill", ext, on=T + timedelta(days=1), hour=12)
    assert datetime.fromisoformat(str(out["valid_until"])) == _ist_midnight(T + timedelta(days=2))

    with pytest.raises(InvalidState, match="more than 24 hours"):
        run(
            company,
            "accountant",
            "gst.cancel_eway_bill",
            {"eway_bill_id": bid, "reason": "others", "remark": "late"},
            on=T + timedelta(days=1),
            hour=11,
        )
    with pytest.raises(InvalidState, match="credit note"):
        run(
            company,
            "accountant",
            "o2c.cancel_invoice",
            {"invoice_id": inv["id"], "reason": "Wrong"},
            on=T + timedelta(days=1),
            hour=11,
            approvals=[fh2(company)],
        )
    after = eway.eway_bills(ctx(company, on=T + timedelta(days=3)))
    assert after["counts"]["expired"] == 1


def test_part_a_then_vehicle_then_cancel(company, gst_co) -> None:  # type: ignore[no-untyped-def]  # noqa: F811
    inv = _big_invoice(company, gst_co)
    with pytest.raises(Exception, match="transporter"):
        run(
            company,
            "accountant",
            "gst.generate_eway_bill",
            {"invoice_id": inv["id"], "distance_km": 900, "to_pincode": "560025"},
        )
    out = do(
        company,
        "accountant",
        "gst.generate_eway_bill",
        {
            "invoice_id": inv["id"],
            "distance_km": 900,
            "to_pincode": "560025",
            "transporter_gstin": gstin_29(),
            "transporter_name": "Konkan Roadways",
        },
        hour=8,
    )
    assert out["status"] == "part_a" and out["valid_until"] is None
    bid = out["id"]
    vehicle = {"eway_bill_id": bid, "vehicle_no": "MH12AB1234", "place": "Pune"}
    do(company, "accountant", "gst.update_eway_vehicle", vehicle, hour=9)
    with pytest.raises(InvalidState, match="say why"):
        run(company, "accountant", "gst.update_eway_vehicle", {**vehicle, "vehicle_no": "MH14XY9999"}, hour=9)
    d = eway.eway_detail(ctx(company), uuid.UUID(bid))
    assert d["status"] == "active"
    assert datetime.fromisoformat(str(d["valid_until"])) == _ist_midnight(T + timedelta(days=5))
    do(
        company,
        "accountant",
        "gst.cancel_eway_bill",
        {"eway_bill_id": bid, "reason": "data_entry_mistake", "remark": "Wrong distance"},
        hour=10,
    )
    assert Q.get_doc(company.ctx(), "invoices", inv["id"])["eway_bill"] is None
    do(
        company,
        "accountant",
        "o2c.cancel_invoice",
        {"invoice_id": inv["id"], "reason": "Duplicate"},
        approvals=[fh2(company)],
    )


def gstin_29() -> str:
    from .conftest import gstin

    return gstin("29", "AAKCR1234M")


# ------------------------------------------------------------------ reverse charge and GSTR-3B


def test_reverse_charge_tax_is_paid_in_cash_not_from_credit(company, buyer) -> None:  # type: ignore[no-untyped-def]  # noqa: F811
    bill = P.do(
        company,
        "accountant",
        "p2p.create_bill",
        {
            "supplier_id": buyer["adv"],
            "supplier_invoice_no": "EC-09",
            "supplier_invoice_date": "2026-07-06",
            "reverse_charge": True,
            "tds_section": "none",
            "lines": [{"account": "6600", "description": "Legal advice", "rate": "20000", "gst_rate": "18"}],
        },
    )
    P.do(company, "accountant", "p2p.submit_bill", {"bill_id": bill["id"]})
    pay_on = date(2026, 8, 20)
    summary = GQ.gst_summary(P.ctx(company, today=pay_on), date(2026, 7, 1), date(2026, 7, 31))
    assert summary["reverse_charge"] == D("3600")
    out = P.do(
        company,
        "accountant",
        "gl.settle_gst",
        {"period_end": "2026-07-31", "date": pay_on.isoformat(), "reference": "CPIN-RCM"},
        today=pay_on,
        approvals=[P.fh2(company)],
    )
    assert D(out["reverse_charge_paid"]) == D("3600") and D(out["paid_from_bank"]) == D("3600")
    assert P.bal(company, "rcm_payable") == 0
    assert P.bal(company, "cgst_in") == D("1800")  # the credit is kept for output tax
    assert gl.trial_balance(P.ctx(company))["balanced"]
    r3b = GSTQ.gstr3b(P.ctx(company, today=pay_on), "2026-07")
    assert r3b["reverse_charge_inward"]["txval"] == D("20000") and r3b["reverse_charge_inward"]["camt"] == D("1800")
    assert r3b["itc"]["reverse_charge"]["camt"] == D("1800")
    assert r3b["payment"]["status"] == "paid" and r3b["payment"]["reverse_charge_cash"] == D("3600")
    assert r3b["json"]["itc_elg"]["itc_avl"][2]["ty"] == "ISRC"


def test_gstr3b_nets_credit_notes_and_lists_unregistered_inter_state(company, gst_co) -> None:  # type: ignore[no-untyped-def]  # noqa: F811
    on = T.replace(day=1) if T.day > 1 else T
    inv = invoice(company, gst_co["c2"], on, [{"sku": "KETTLE-2L", "qty": "2"}])  # 2900 IGST 522
    line = Q.get_doc(company.ctx(), "invoices", inv["id"])["lines"][0]
    cn = do(
        company,
        "accountant",
        "o2c.create_credit_note",
        {
            "invoice_id": inv["id"],
            "reason": "return",
            "restock": True,
            "lines": [{"invoice_line_id": line["id"], "qty": "1"}],
        },
    )
    do(company, "accountant", "o2c.submit_credit_note", {"credit_note_id": cn["id"]})
    walk_in = do(company, "admin", "o2c.create_customer", {"name": "Walk-in Goa", "state_code": "30"})
    invoice(company, walk_in["id"], on, [{"sku": "MUG-01", "qty": "10"}])
    r = GSTQ.gstr3b(ctx(company), f"{on:%Y-%m}")
    assert r["outward"]["txval"] == D("1450") + D("1995")
    assert r["outward"]["iamt"] == D("261") + D("359.10")
    assert r["unregistered_inter_state"] == [{"pos": "30", "txval": D("1995"), "iamt": D("359.10")}]
    assert r["json"]["sup_details"]["osup_det"]["txval"] == float(D("3445"))
    assert r["json"]["ret_period"] == f"{on:%m%Y}"
    igst = next(row for row in r["payment"]["rows"] if row["head"] == "igst")
    assert D(igst["payable"]) == D(igst["cash"]) + sum(D(v) for v in igst["by"].values())
