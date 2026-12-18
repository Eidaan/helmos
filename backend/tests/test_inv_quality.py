"""Inventory depth: stock types (free, in quality inspection, blocked), inspection lots from
purchase receipts, scrapping and returning rejected stock, physical inventory counts against
frozen book quantities, adjustment reasons that write stock off, and the stock statement and
ageing reports. Every posting must keep the books balanced and stock agreeing with the
inventory account."""

from __future__ import annotations

import uuid
from decimal import Decimal as D

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from helmos.api.app import create_app
from helmos.kernel.errors import InvalidInput, InvalidState
from helmos.kernel.models import User
from helmos.modules.gl import queries as GQ
from helmos.modules.inv import queries as IQ
from helmos.modules.inv.models import InspectionLot, StockLot
from helmos.modules.ledger import service as gl
from helmos.modules.o2c.models import Item
from helmos.modules.p2p import queries as BQ

from .conftest import PASSWORD
from .test_p2p import bal, buyer, ctx, do, fh2, order, run  # noqa: F401  (buyer is a fixture)


@pytest.fixture
def bp(buyer):  # type: ignore[no-untyped-def]  # noqa: F811
    """The purchasing company from the main purchase tests."""
    return buyer


def books_ok(company) -> None:  # type: ignore[no-untyped-def]
    c = ctx(company)
    assert gl.trial_balance(c)["balanced"]
    assert IQ.valuation_check(c)["difference"] == 0
    assert GQ.payables_check(c)["difference"] == 0


def summary(company, sku: str) -> dict:  # type: ignore[type-arg]
    return next(r for r in IQ.stock_summary(ctx(company), q=sku)["items"] if r["sku"] == sku)


def inspected_item(company, sku: str = "SAFFRON-1") -> str:  # type: ignore[no-untyped-def]
    it = do(
        company,
        "admin",
        "o2c.create_item",
        {"sku": sku, "name": "Saffron 1 g", "hsn": "0910", "rate": "450", "gst_rate": "5"},
    )
    do(company, "admin", "inv.set_item_stock", {"sku": sku, "inspect_on_receipt": True})
    return it["id"]


def receive_inspected(company, supplier: str, sku: str, qty: str, rate: str):  # type: ignore[no-untyped-def]
    po = order(company, supplier, [{"sku": sku, "qty": qty, "rate": rate}])
    g = do(company, "admin", "p2p.receive_goods", {"po_id": po["id"], "lines": [{"sku": sku, "qty": qty}]})
    assert len(g["inspection_lots"]) == 1
    lot = company.session.execute(
        select(InspectionLot).where(InspectionLot.receipt_id == uuid.UUID(g["id"]))
    ).scalar_one()
    return po, g, lot


def test_inspected_receipt_waits_in_quality_then_splits_on_the_decision(company, bp) -> None:  # type: ignore[no-untyped-def]
    inspected_item(company)
    po, g, lot = receive_inspected(company, bp["leaf"], "SAFFRON-1", "100", "300")
    row = summary(company, "SAFFRON-1")
    assert row["qty"] == D("100") and row["quality_qty"] == D("100") and row["free_qty"] == D("0")
    assert row["value"] == D("30000.00")  # still in stock at the order rate, Dr inventory Cr GRNI
    assert IQ.item_stock_map(ctx(company)).get(lot.item_id) == D("0")
    books_ok(company)

    # nothing in quality can be moved or sold
    with_tf = run(
        company,
        "admin",
        "inv.create_stock_entry",
        {
            "kind": "adjustment",
            "reason": "Testing a pick",
            "reason_code": "damaged",
            "lines": [{"sku": "SAFFRON-1", "qty": "-1"}],
        },
    )
    try:
        do(company, "admin", "inv.submit_stock_entry", {"entry_id": with_tf.result["id"]})
        raise AssertionError("quality stock was picked")
    except InvalidState as e:
        assert "in quality inspection" in str(e)

    # a rejection needs a reason
    try:
        do(
            company,
            "admin",
            "inv.record_inspection",
            {"lot_id": str(lot.id), "accepted_qty": "95", "rejected_qty": "5"},
        )
        raise AssertionError("rejection without a reason")
    except InvalidInput:
        pass
    try:
        do(
            company,
            "admin",
            "inv.record_inspection",
            {"lot_id": str(lot.id), "accepted_qty": "90", "rejected_qty": "5", "defect": "damp"},
        )
        raise AssertionError("quantities that do not add up")
    except InvalidInput:
        pass

    out = do(
        company,
        "admin",
        "inv.record_inspection",
        {
            "lot_id": str(lot.id),
            "accepted_qty": "92",
            "rejected_qty": "8",
            "checks": [
                {"name": "Moisture", "result": "fail", "note": "8 packs damp"},
                {"name": "Seal intact", "result": "pass"},
            ],
            "defect": "Moisture",
        },
    )
    assert out["status"] == "decided"
    lots = (
        company.session.execute(
            select(StockLot).where(StockLot.move_id == lot.move_id).order_by(StockLot.stock_type.desc())
        )
        .scalars()
        .all()
    )
    assert [(x.stock_type, x.qty_left, x.rate) for x in lots] == [
        ("unrestricted", D("92"), D("300")),
        ("blocked", D("8"), D("300")),
    ]
    row = summary(company, "SAFFRON-1")
    assert (row["free_qty"], row["quality_qty"], row["blocked_qty"]) == (D("92"), D("0"), D("8"))
    try:
        do(
            company,
            "admin",
            "inv.record_inspection",
            {"lot_id": str(lot.id), "accepted_qty": "100", "rejected_qty": "0"},
        )
        raise AssertionError("decided twice")
    except InvalidState:
        pass

    # the receipt can no longer be cancelled; the rejected goods go back to the supplier instead
    try:
        do(
            company,
            "admin",
            "inv.cancel_stock_entry",
            {"entry_id": str(lot.stock_entry_id), "reason": "wrong"},
            approvals=[fh2(company)],
        )
        raise AssertionError("cancelled an inspected receipt")
    except InvalidState as e:
        assert "inspected" in str(e)
    gline = BQ.order_detail(ctx(company), uuid.UUID(po["id"]))["receipts"][-1]["lines"][0]
    do(
        company,
        "admin",
        "p2p.return_goods",
        {"receipt_id": g["id"], "reason": "quality", "lines": [{"receipt_line_id": gline["id"], "qty": "8"}]},
    )
    company.session.refresh(lot)
    assert lot.returned_qty == D("8")
    row = summary(company, "SAFFRON-1")
    assert (row["qty"], row["free_qty"], row["blocked_qty"]) == (D("92"), D("92"), D("0"))
    detail = IQ.inspection_lot(ctx(company), lot.id)
    assert detail["receipt"]["number"] == g["number"] and detail["returns"][0]["qty"] == D("8")
    assert detail["rejected_left"] == D("0")
    books_ok(company)


def test_return_waits_for_an_open_inspection(company, bp) -> None:  # type: ignore[no-untyped-def]
    inspected_item(company)
    po, g, lot = receive_inspected(company, bp["leaf"], "SAFFRON-1", "10", "300")
    gline = BQ.order_detail(ctx(company), uuid.UUID(po["id"]))["receipts"][-1]["lines"][0]
    try:
        do(
            company,
            "admin",
            "p2p.return_goods",
            {"receipt_id": g["id"], "reason": "quality", "lines": [{"receipt_line_id": gline["id"], "qty": "2"}]},
        )
        raise AssertionError("returned stock still under inspection")
    except InvalidState as e:
        assert lot.number in str(e)
    # an open lot cancels with its receipt
    do(
        company,
        "admin",
        "inv.cancel_stock_entry",
        {"entry_id": str(lot.stock_entry_id), "reason": "keyed twice"},
        approvals=[fh2(company)],
    )
    company.session.refresh(lot)
    assert lot.status == "cancelled"
    books_ok(company)


def test_scrapping_rejected_stock_writes_it_off(company, bp) -> None:  # type: ignore[no-untyped-def]
    inspected_item(company)
    _, _, lot = receive_inspected(company, bp["leaf"], "SAFFRON-1", "100", "300")
    do(
        company,
        "admin",
        "inv.record_inspection",
        {"lot_id": str(lot.id), "accepted_qty": "40", "rejected_qty": "60", "defect": "Wrong grade"},
    )
    assert summary(company, "SAFFRON-1")["blocked_qty"] == D("60")
    wo0, inv0 = bal(company, "stock_write_off"), bal(company, "inventory")
    out = do(
        company,
        "admin",
        "inv.scrap_rejected",
        {"lot_id": str(lot.id), "qty": "5", "reason": "Burnt in transit, supplier will not take it back"},
    )
    assert D(out["value"]) == D("1500.00")
    assert bal(company, "stock_write_off") - wo0 == D("1500.00")
    assert bal(company, "inventory") - inv0 == D("-1500.00")
    # more than Rs 10,000 needs a finance head
    big = run(company, "admin", "inv.scrap_rejected", {"lot_id": str(lot.id), "qty": "40", "reason": "Burnt"})
    assert big.status == "pending_approval"
    try:
        do(company, "admin", "inv.scrap_rejected", {"lot_id": str(lot.id), "qty": "56", "reason": "Burnt"})
        raise AssertionError("scrapped more than is blocked")
    except InvalidInput:
        pass
    detail = IQ.inspection_lot(ctx(company), lot.id)
    assert detail["scrapped_qty"] == D("5") and len(detail["journals"]) == 1
    books_ok(company)


def test_landed_cost_reaches_both_halves_of_a_split_lot(company, bp) -> None:  # type: ignore[no-untyped-def]
    inspected_item(company)
    _, g, lot = receive_inspected(company, bp["leaf"], "SAFFRON-1", "100", "300")
    do(
        company,
        "admin",
        "inv.record_inspection",
        {"lot_id": str(lot.id), "accepted_qty": "75", "rejected_qty": "25", "defect": "Short weight"},
    )
    fb = do(
        company,
        "accountant",
        "p2p.create_bill",
        {
            "supplier_id": bp["leaf"],
            "supplier_invoice_no": "ALC/FRT/77",
            "supplier_invoice_date": "2026-07-09",
            "lines": [{"receipt_id": g["id"], "hsn": "9965", "rate": "1000", "gst_rate": "5"}],
        },
    )
    do(company, "accountant", "p2p.submit_bill", {"bill_id": fb["id"]})
    rates = {
        x.stock_type: x.rate
        for x in company.session.execute(select(StockLot).where(StockLot.move_id == lot.move_id)).scalars()
    }
    assert rates == {"unrestricted": D("310"), "blocked": D("310")}
    books_ok(company)


def test_physical_count_posts_differences_against_the_frozen_book(company, bp) -> None:  # type: ignore[no-untyped-def]
    c = do(company, "admin", "inv.create_stock_count", {"items": [{"sku": "TEA-500"}, {"sku": "MUG-01"}]})
    sc = IQ.stock_count(ctx(company), uuid.UUID(c["id"]))
    assert [ln["sku"] for ln in sc["lines"]] == ["MUG-01", "TEA-500"]
    tea = next(ln for ln in sc["lines"] if ln["sku"] == "TEA-500")
    mug = next(ln for ln in sc["lines"] if ln["sku"] == "MUG-01")
    assert tea["book_qty"] == D("1000")
    try:
        do(company, "admin", "inv.create_stock_count", {})
        raise AssertionError("two counts open for one warehouse")
    except InvalidState:
        pass
    try:
        do(company, "admin", "inv.post_stock_count", {"count_id": c["id"]})
        raise AssertionError("posted before counting")
    except InvalidState as e:
        assert "still to count" in str(e)
    # stock moves after the freeze: the count still compares with the frozen book quantity
    do(
        company,
        "admin",
        "inv.submit_stock_entry",
        {
            "entry_id": do(
                company,
                "admin",
                "inv.create_stock_entry",
                {
                    "kind": "receipt",
                    "supplier": "Assam Leaf Co",
                    "lines": [{"sku": "TEA-500", "qty": "50", "rate": "150"}],
                },
            )["id"]
        },
    )
    out = do(
        company,
        "admin",
        "inv.enter_counts",
        {"count_id": c["id"], "lines": [{"line_id": tea["id"], "counted_qty": "996", "notes": "4 packs torn"}]},
    )
    assert out["status"] == "open" and out["lines_left"] == 1
    out = do(
        company,
        "admin",
        "inv.enter_counts",
        {"count_id": c["id"], "lines": [{"line_id": mug["id"], "counted_qty": "1002"}]},
    )
    assert out["status"] == "counted"
    sc = IQ.stock_count(ctx(company), uuid.UUID(c["id"]))
    assert next(ln for ln in sc["lines"] if ln["sku"] == "TEA-500")["moved_since"] is True
    adj0 = bal(company, "stock_adjustment")
    posted = do(company, "admin", "inv.post_stock_count", {"count_id": c["id"]})
    assert posted["differences"] == 2
    assert D(posted["loss_value"]) == D("600.00") and D(posted["gain_value"]) == D("220.00")
    assert bal(company, "stock_adjustment") - adj0 == D("380.00")
    assert summary(company, "TEA-500")["qty"] == D("1046")
    assert summary(company, "MUG-01")["qty"] == D("1002")
    sc = IQ.stock_count(ctx(company), uuid.UUID(c["id"]))
    assert sc["status"] == "posted" and sc["stock_entry"] is not None and len(sc["journals"]) == 1
    entry = IQ.get_entry(ctx(company), uuid.UUID(sc["stock_entry"]["id"]))
    assert entry["reason_code"] == "count" and entry["count"]["number"] == sc["number"]
    books_ok(company)


def test_large_count_write_off_waits_for_a_finance_head(company, bp) -> None:  # type: ignore[no-untyped-def]
    c = do(company, "admin", "inv.create_stock_count", {"items": [{"sku": "KETTLE-2L"}]})
    line = IQ.stock_count(ctx(company), uuid.UUID(c["id"]))["lines"][0]
    do(
        company,
        "admin",
        "inv.enter_counts",
        {"count_id": c["id"], "lines": [{"line_id": line["id"], "counted_qty": "180"}]},
    )
    out = run(company, "admin", "inv.post_stock_count", {"count_id": c["id"]})
    assert out.status == "pending_approval"  # 20 kettles at 900 = 18,000
    do(company, "admin", "inv.cancel_stock_count", {"count_id": c["id"], "reason": "Recount next week"})
    assert IQ.stock_counts(ctx(company))[0]["status"] == "cancelled"


def test_damaged_stock_is_written_off_not_booked_as_a_count_difference(company, bp) -> None:  # type: ignore[no-untyped-def]
    wo0, adj0 = bal(company, "stock_write_off"), bal(company, "stock_adjustment")
    se = do(
        company,
        "admin",
        "inv.create_stock_entry",
        {
            "kind": "adjustment",
            "reason": "Rain leak in the godown",
            "reason_code": "damaged",
            "lines": [{"sku": "MUG-01", "qty": "-10"}],
        },
    )
    do(company, "admin", "inv.submit_stock_entry", {"entry_id": se["id"]})
    assert bal(company, "stock_write_off") - wo0 == D("1100.00")
    assert bal(company, "stock_adjustment") == adj0
    rows = IQ.list_entries(ctx(company), kind="adjustment")
    assert rows[0]["reason_label"] == "Damaged"
    books_ok(company)


def test_stock_statement_and_ageing_agree_with_the_stock_value(company, bp) -> None:  # type: ignore[no-untyped-def]
    c = ctx(company)
    stmt = IQ.stock_statement(c, start=c.today.replace(day=1), end=c.today)
    tea = next(r for r in stmt["items"] if r["sku"] == "TEA-500")
    assert tea["closing_qty"] == tea["opening_qty"] + tea["in_qty"] - tea["out_qty"]
    total = IQ.valuation_check(c)["stock"]
    assert stmt["totals"]["closing_value"] == total
    ageing = IQ.stock_ageing(c)
    assert ageing["total_value"] == total
    assert ageing["buckets"] == ["0-30", "31-60", "61-90", "91-180", "180+"]


def test_quality_and_count_reads_over_the_api(company, bp) -> None:  # type: ignore[no-untyped-def]
    inspected_item(company)
    _, _, lot = receive_inspected(company, bp["leaf"], "SAFFRON-1", "10", "300")
    company.session.commit()
    api = TestClient(create_app())
    email = company.session.get(User, company.users["admin"]).email
    tok = api.post("/api/auth/login", json={"email": email, "password": PASSWORD}).json()["token"]
    h = {"Authorization": f"Bearer {tok}"}
    lots = api.get("/api/inventory/inspections?status=open", headers=h).json()
    assert lots["summary"]["open"] == 1 and lots["lots"][0]["number"] == lot.number
    d = api.get(f"/api/inventory/inspections/{lot.id}", headers=h).json()
    assert d["receipt"]["order"] and d["status"] == "open"
    assert api.get("/api/inventory/counts", headers=h).status_code == 200
    st = api.get("/api/inventory/reports/statement", headers=h).json()
    assert st["items"]
    ag = api.get("/api/inventory/reports/ageing", headers=h).json()
    assert ag["buckets"][0] == "0-30"
    stock = api.get("/api/inventory/stock?q=SAFFRON", headers=h).json()
    assert D(stock["items"][0]["quality_qty"]) == D("10")
    _ = Item


def test_inventory_document_journals_api(company, bp) -> None:  # type: ignore[no-untyped-def]
    inspected_item(company)
    _, _, lot = receive_inspected(company, bp["leaf"], "SAFFRON-1", "10", "300")
    do(
        company,
        "admin",
        "inv.record_inspection",
        {"lot_id": str(lot.id), "accepted_qty": "6", "rejected_qty": "4", "defect": "Damp"},
    )
    do(company, "admin", "inv.scrap_rejected", {"lot_id": str(lot.id), "qty": "4", "reason": "Mould"})
    company.session.commit()
    c = TestClient(create_app())
    email = company.session.get(User, company.users["admin"]).email
    tok = c.post("/api/auth/login", json={"email": email, "password": PASSWORD}).json()["token"]
    h = {"Authorization": f"Bearer {tok}"}
    js = c.get(f"/api/inventory/docs/inspection/{lot.id}/journals", headers=h).json()
    assert len(js) == 1 and sum(D(ln["debit"]) for ln in js[0]["lines"]) == D("1200.00")
    assert c.get(f"/api/inventory/docs/count/{uuid.uuid4()}/journals", headers=h).status_code == 404
