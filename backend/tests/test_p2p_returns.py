"""Purchase depth: returns to suppliers before and after billing, supplier debit notes, advances
set against later bills, landed cost on received goods, the purchase document flow, and the
payables control check. Every posting must leave the books balanced, stock agreeing with the
inventory account, and payables agreeing with the supplier ledger."""

from __future__ import annotations

import uuid
from decimal import Decimal as D

import pytest
from sqlalchemy import select

from helmos.kernel.errors import InvalidInput, InvalidState
from helmos.modules.gl import queries as GQ
from helmos.modules.gst.models import InwardInvoice
from helmos.modules.inv import queries as IQ
from helmos.modules.inv.models import StockLot
from helmos.modules.ledger import service as gl
from helmos.modules.o2c.models import Item
from helmos.modules.p2p import queries as BQ
from helmos.modules.p2p.models import PurchaseBill, PurchaseOrderLine

from .test_p2p import bal, buyer, ctx, do, fh2, order, po_lines  # noqa: F401  (buyer is a fixture)


@pytest.fixture
def bp(buyer):  # type: ignore[no-untyped-def]  # noqa: F811
    """The purchasing company from the main purchase tests."""
    return buyer


def books_ok(company) -> None:  # type: ignore[no-untyped-def]
    c = ctx(company)
    assert gl.trial_balance(c)["balanced"]
    assert IQ.valuation_check(c)["difference"] == 0
    assert GQ.payables_check(c)["difference"] == 0


def receipt_lines(company, po_id: str) -> list[dict]:  # type: ignore[type-arg]
    return BQ.order_detail(ctx(company), uuid.UUID(po_id))["receipts"][-1]["lines"]


def receive(company, po_id: str, sku: str, qty: str) -> dict:  # type: ignore[type-arg]
    return do(company, "admin", "p2p.receive_goods", {"po_id": po_id, "lines": [{"sku": sku, "qty": qty}]})


def bill_order(company, supplier: str, po_id: str, no: str, qty: str, rate: str) -> dict:  # type: ignore[type-arg]
    line = po_lines(company, po_id)[0]
    b = do(
        company,
        "accountant",
        "p2p.create_bill",
        {
            "supplier_id": supplier,
            "po_id": po_id,
            "supplier_invoice_no": no,
            "supplier_invoice_date": "2026-07-09",
            "lines": [{"po_line_id": line["id"], "qty": qty, "rate": rate}],
        },
    )
    do(company, "accountant", "p2p.submit_bill", {"bill_id": b["id"]})
    return b


def test_return_before_billing_clears_goods_received_not_invoiced(company, bp) -> None:  # type: ignore[no-untyped-def]
    po = order(company, bp["leaf"], [{"sku": "TEA-500", "qty": "100", "rate": "160"}])
    grni0 = bal(company, "grni")
    receive(company, po["id"], "TEA-500", "100")
    assert bal(company, "grni") - grni0 == D("-16000.00")
    gline = receipt_lines(company, po["id"])[0]
    grn = BQ.order_detail(ctx(company), uuid.UUID(po["id"]))["receipts"][-1]

    out = do(
        company,
        "admin",
        "p2p.return_goods",
        {"receipt_id": grn["id"], "reason": "damaged", "lines": [{"receipt_line_id": gline["id"], "qty": "20"}]},
    )
    assert out["debit_notes"] == [] and out["order_status"] == "partly_received"
    assert bal(company, "grni") - grni0 == D("-12800.00")  # 20 x 160 came back off
    pl = company.session.get(PurchaseOrderLine, uuid.UUID(po_lines(company, po["id"])[0]["id"]))
    assert pl is not None and pl.received_qty == 80 and pl.received_value == D("12800.00")
    books_ok(company)

    with pytest.raises(InvalidInput, match="cannot go back"):
        do(
            company,
            "admin",
            "p2p.return_goods",
            {"receipt_id": grn["id"], "reason": "excess", "lines": [{"receipt_line_id": gline["id"], "qty": "81"}]},
        )
    # The order expects the 20 again; the replacement can be received.
    receive(company, po["id"], "TEA-500", "20")
    flow = BQ.document_flow(ctx(company), "purchase_returns", uuid.UUID(out["id"]))["nodes"]
    kinds = [n["kind"] for n in flow]
    assert kinds[0] == "purchase_orders" and "purchase_returns" in kinds and kinds.count("goods_receipts") == 2
    ret_node = next(n for n in flow if n["kind"] == "purchase_returns")
    assert ret_node["current"] and ret_node["journals"]


def test_return_after_billing_raises_a_debit_note_on_the_bill(company, bp) -> None:  # type: ignore[no-untyped-def]
    po = order(company, bp["leaf"], [{"sku": "MUG-01", "qty": "50", "rate": "120"}])
    receive(company, po["id"], "MUG-01", "50")
    bill = bill_order(company, bp["leaf"], po["id"], "ALC/26-27/0501", "50", "120")
    b = company.session.get(PurchaseBill, uuid.UUID(bill["id"]))
    assert b is not None and b.outstanding == D("7080.00")
    cgst0, pay0 = bal(company, "cgst_in"), bal(company, "payable")
    grn = BQ.order_detail(ctx(company), uuid.UUID(po["id"]))["receipts"][-1]

    out = do(
        company,
        "admin",
        "p2p.return_goods",
        {
            "receipt_id": grn["id"],
            "reason": "quality",
            "supplier_note_no": "ALC-CN-0091",
            "lines": [{"receipt_line_id": grn["lines"][0]["id"], "qty": "10"}],
        },
    )
    [note] = out["debit_notes"]
    assert note["amount"] == "1416.00" and note["applied"] == "1416.00" and note["unapplied"] == "0.00"
    assert bal(company, "cgst_in") - cgst0 == D("-108.00")
    assert bal(company, "payable") - pay0 == D("1416.00")
    company.session.refresh(b)
    assert b.outstanding == D("5664.00") and b.status == "partly_paid"
    reg = company.session.execute(select(InwardInvoice).where(InwardInvoice.reference == note["number"])).scalar_one()
    assert reg.number == "ALC-CN-0091" and reg.taxable == D("-1200.00") and reg.cgst == D("-108.00")
    assert out["order_status"] == "partly_received"
    books_ok(company)

    detail = BQ.bill_detail(ctx(company), b.id)
    assert detail["debit_notes"][0]["number"] == note["number"]
    assert detail["lines"][0]["debited_qty"] == 10
    with pytest.raises(InvalidState, match="debit note"):
        do(
            company,
            "finance_head",
            "p2p.cancel_bill",
            {"bill_id": bill["id"], "reason": "wrong supplier"},
            approvals=[fh2(company)],
        )
    # The replacement arrives and is billed like any other receipt.
    receive(company, po["id"], "MUG-01", "10")
    bill_order(company, bp["leaf"], po["id"], "ALC/26-27/0502", "10", "120")
    assert po_lines(company, po["id"])[0]["returned_qty"] == 10
    books_ok(company)


def test_price_debit_note_and_an_advance_set_against_a_bill(company, bp) -> None:  # type: ignore[no-untyped-def]
    b = do(
        company,
        "accountant",
        "p2p.create_bill",
        {
            "supplier_id": bp["leaf"],
            "supplier_invoice_no": "ALC/SRV/77",
            "supplier_invoice_date": "2026-07-09",
            "lines": [{"account": "6900", "description": "Packing material", "rate": "10000", "gst_rate": "18"}],
        },
    )
    do(company, "accountant", "p2p.submit_bill", {"bill_id": b["id"]})
    line = BQ.bill_detail(ctx(company), uuid.UUID(b["id"]))["lines"][0]
    exp0 = gl.balances(ctx(company), codes=["6900"]).get("6900", D("0"))
    with pytest.raises(InvalidInput, match="left to reduce"):
        do(
            company,
            "accountant",
            "p2p.raise_debit_note",
            {
                "bill_id": b["id"],
                "reason": "price",
                "lines": [{"bill_line_id": line["id"], "qty": "1", "rate": "10001"}],
            },
        )
    note = do(
        company,
        "accountant",
        "p2p.raise_debit_note",
        {"bill_id": b["id"], "reason": "discount", "lines": [{"bill_line_id": line["id"], "qty": "1", "rate": "1000"}]},
    )
    assert note["amount"] == "1180.00" and note["unapplied"] == "0.00"
    assert gl.balances(ctx(company), codes=["6900"]).get("6900", D("0")) - exp0 == D("-1000.00")

    adv = do(
        company,
        "accountant",
        "p2p.record_payment",
        {"supplier_id": bp["leaf"], "amount": "5000", "on_account": True, "reference": "Advance for August"},
    )
    assert D(adv["unallocated"]) == D("5000")
    books_ok(company)
    sup = BQ.supplier_detail(ctx(company), uuid.UUID(bp["leaf"]))
    assert sup["unapplied_credit"] == D("5000.00") and sup["open_credits"][0]["kind"] == "payment"
    out = do(company, "accountant", "p2p.apply_supplier_credit", {"source": "payment", "source_id": adv["id"]})
    assert out["applied"][0]["bill"] == b["number"] and out["left"] == "0.00"
    bill = company.session.get(PurchaseBill, uuid.UUID(b["id"]))
    assert bill is not None and bill.outstanding == D("11800.00") - D("1180.00") - D("5000.00")
    books_ok(company)
    with pytest.raises(InvalidState, match="nothing left"):
        do(company, "accountant", "p2p.apply_supplier_credit", {"source": "payment", "source_id": adv["id"]})


def test_landed_cost_goes_to_stock_on_hand_and_the_rest_to_cost_of_sales(company, bp) -> None:  # type: ignore[no-untyped-def]
    do(
        company,
        "admin",
        "o2c.create_item",
        {"sku": "SPICE-1", "name": "Spice mix", "hsn": "0910", "rate": "180", "gst_rate": "5"},
    )
    po = order(company, bp["leaf"], [{"sku": "SPICE-1", "qty": "100", "rate": "100"}])
    g = receive(company, po["id"], "SPICE-1", "100")
    gline = receipt_lines(company, po["id"])[0]
    do(
        company,
        "admin",
        "p2p.return_goods",
        {"receipt_id": g["id"], "reason": "excess", "lines": [{"receipt_line_id": gline["id"], "qty": "40"}]},
    )
    inv0, cogs0 = bal(company, "inventory"), bal(company, "cogs")
    assert BQ.list_receipts(ctx(company))[0]["number"] == g["number"]

    fb = do(
        company,
        "accountant",
        "p2p.create_bill",
        {
            "supplier_id": bp["leaf"],
            "supplier_invoice_no": "ALC/FRT/12",
            "supplier_invoice_date": "2026-07-09",
            "lines": [{"receipt_id": g["id"], "hsn": "9965", "rate": "1000", "gst_rate": "5"}],
        },
    )
    assert fb["match"] == "no_order" and fb["exceptions"] == []
    do(company, "accountant", "p2p.submit_bill", {"bill_id": fb["id"]})
    assert bal(company, "inventory") - inv0 == D("600.00")  # 60 of 100 still on hand
    assert bal(company, "cogs") - cogs0 == D("400.00")
    lot = company.session.execute(
        select(StockLot).join(Item, Item.id == StockLot.item_id).where(Item.sku == "SPICE-1", StockLot.qty_left > 0)
    ).scalar_one()
    assert lot.rate == D("110")
    landed = BQ.bill_detail(ctx(company), uuid.UUID(fb["id"]))["lines"][0]["landed"]
    assert landed["lines"][0]["on_hand"] == "600.00"
    books_ok(company)
    flow = BQ.document_flow(ctx(company), "purchase_orders", uuid.UUID(po["id"]))["nodes"]
    assert any(n["kind"] == "purchase_bills" and n.get("landed_cost") for n in flow)

    do(
        company,
        "finance_head",
        "p2p.cancel_bill",
        {"bill_id": fb["id"], "reason": "billed twice"},
        approvals=[fh2(company)],
    )
    assert bal(company, "inventory") == inv0 and bal(company, "cogs") == cogs0
    company.session.refresh(lot)
    assert lot.rate == D("100")
    books_ok(company)


def test_purchase_return_reads_over_the_api(company, bp) -> None:  # type: ignore[no-untyped-def]
    from fastapi.testclient import TestClient

    from helmos.api.app import create_app
    from helmos.kernel.models import User

    from .conftest import PASSWORD

    po = order(company, bp["leaf"], [{"sku": "MUG-01", "qty": "30", "rate": "120"}])
    receive(company, po["id"], "MUG-01", "30")
    bill = bill_order(company, bp["leaf"], po["id"], "ALC/26-27/0601", "30", "120")
    grn = BQ.order_detail(ctx(company), uuid.UUID(po["id"]))["receipts"][-1]
    ret = do(
        company,
        "admin",
        "p2p.return_goods",
        {
            "receipt_id": grn["id"],
            "reason": "damaged",
            "lines": [{"receipt_line_id": grn["lines"][0]["id"], "qty": "5"}],
        },
    )
    note_id = ret["debit_notes"][0]["id"]
    company.session.commit()

    client = TestClient(create_app())
    email = company.session.get(User, company.users["admin"]).email
    tok = client.post("/api/auth/login", json={"email": email, "password": PASSWORD}).json()["token"]
    h = {"Authorization": f"Bearer {tok}"}

    def get(path: str):  # type: ignore[no-untyped-def]
        r = client.get(f"/api{path}", headers=h)
        assert r.status_code == 200, (path, r.text)
        return r.json()

    assert any(g["id"] == grn["id"] for g in get("/p2p/receipts"))
    assert any(r["id"] == ret["id"] for r in get("/p2p/returns"))
    assert get(f"/p2p/returns/{ret['id']}")["debit_notes"][0]["id"] == note_id
    assert any(n["id"] == note_id for n in get("/p2p/debit-notes?status=applied"))
    note = get(f"/p2p/debit-notes/{note_id}")
    assert note["return"]["id"] == ret["id"] and note["allocations"][0]["bill"]["id"] == bill["id"]
    kinds = {n["kind"] for n in get(f"/p2p/docs/purchase_bills/{bill['id']}/flow")["nodes"]}
    assert {"purchase_orders", "goods_receipts", "purchase_returns", "purchase_bills", "supplier_debit_notes"} <= kinds
    assert get(f"/p2p/docs/purchase_returns/{ret['id']}/journals")
    assert len(get(f"/p2p/docs/goods_receipts/{grn['id']}/journals")) >= 1
    assert get("/gl/close")["checks"]["payables"]["difference"] in ("0", "0.00")
