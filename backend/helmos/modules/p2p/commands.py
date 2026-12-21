"""Procure-to-Pay commands.

Document lifecycle (corrections are reversals, never edits of posted data):

* Purchase order: draft -> open -> partly_received -> received -> closed, or cancelled
* Goods receipt: posted when made (stock in at the order rate, Dr inventory, Cr goods received
  not invoiced)
* Supplier bill: draft -> unpaid -> partly_paid -> paid, or cancelled (with a reversal entry)
* Supplier payment: posted when recorded (Dr trade payables, Cr bank)
* TDS deposit: posted when recorded (Dr TDS payable, Cr bank)

Bill posting:

* Order lines for goods that were received: Dr goods received not invoiced at the order rate,
  and any difference to the bill's rate to purchase price variance
* Other lines: Dr the expense account given, or purchases and services
* GST: Dr input tax credit, or Dr GST not claimable when the credit is not available; under
  reverse charge the tax is also Cr GST payable under reverse charge, not owed to the supplier
* Cr TDS payable for tax deducted, and Cr trade payables for the rest, against the supplier
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import delete, func, select

from ...kernel.commands import command
from ...kernel.context import Ctx
from ...kernel.errors import InvalidInput, InvalidState, NotFound
from ...kernel.money import inr
from ...kernel.numbering import next_number
from ..gst.models import Gstr2bLine, InwardInvoice
from ..gst.recon import number_key
from ..ledger import service as gl
from ..ledger.models import Account
from ..o2c.gst import LineTax, line_tax, totals
from ..o2c.models import Item
from . import schemas as S
from . import service as ps
from .models import (
    GoodsReceipt,
    GoodsReceiptLine,
    PurchaseBill,
    PurchaseBillLine,
    PurchaseOrder,
    PurchaseOrderLine,
    Supplier,
    SupplierPayment,
    SupplierPaymentAllocation,
    TdsDeposit,
)

Z = Decimal("0")
OPEN_PO = ("open", "partly_received", "received")
BANK_TRANSFER = ("neft", "rtgs", "imps")
CONTROL_KEYS = (
    "receivable",
    "payable",
    "bank",
    "cash",
    "grni",
    "inventory",
    "wip",
    "cgst_in",
    "sgst_in",
    "igst_in",
    "cgst_out",
    "sgst_out",
    "igst_out",
    "tds_payable",
    "rcm_payable",
    "salary_payable",
)


def _get[T](ctx: Ctx, model: type[T], ident: uuid.UUID, label: str, *, lock: bool = False) -> T:
    q = select(model).where(model.id == ident)  # type: ignore[attr-defined]
    if lock:
        q = q.with_for_update()
    obj = ctx.session.execute(q).scalar_one_or_none()
    if obj is None:
        raise NotFound(f"{label} not found")
    return obj


def _item(ctx: Ctx, item_id: uuid.UUID | None, sku: str | None) -> Item:
    if item_id is not None:
        it = ctx.session.get(Item, item_id)
    else:
        it = ctx.session.execute(select(Item).where(Item.sku == sku)).scalar_one_or_none()
    if it is None or not it.is_active:
        raise InvalidInput(f"item {sku or item_id} not found")
    return it


def _stocked(ctx: Ctx, it: Item) -> bool:
    return ctx.config.inventory.enabled and it.is_stock_item


def _check_gst_rate(ctx: Ctx, rate: Decimal) -> None:
    if str(rate.normalize()) not in {str(Decimal(r).normalize()) for r in ctx.config.gst.rates}:
        raise InvalidInput(f"GST rate {rate}% is not one of this company's rates")


# ------------------------------------------------------------------ suppliers


@command("p2p.create_supplier", stage="draft", doc_type="supplier")
def create_supplier(ctx: Ctx, inp: S.CreateSupplier) -> dict[str, Any]:
    """Add a supplier. Bank details are added separately, with a finance head's approval."""
    ps.require_enabled(ctx)
    if inp.gstin:
        clash = ctx.session.execute(
            select(Supplier.code).where(Supplier.gstin == inp.gstin, Supplier.is_active.is_(True))
        ).scalar_one_or_none()
        if clash:
            raise InvalidState(f"supplier {clash} already has GSTIN {inp.gstin}")
    if inp.tds_section and inp.tds_section not in ctx.config.purchasing.tds:
        raise InvalidInput(f"TDS section {inp.tds_section} is not set up in the purchasing settings")
    assert inp.state_code is not None
    s = Supplier(
        tenant_id=ctx.tenant_id,
        code=next_number(ctx, "supplier"),
        name=inp.name,
        gstin=inp.gstin,
        state_code=inp.state_code,
        pan=inp.pan,
        email=str(inp.email) if inp.email else None,
        phone=inp.phone,
        address=inp.address,
        payment_terms_days=inp.payment_terms_days,
        msme=inp.msme,
        udyam_no=inp.udyam_no,
        tds_section=inp.tds_section,
        aliases=inp.aliases,
        extra=inp.extra,
    )
    ctx.session.add(s)
    ctx.session.flush()
    return {"id": str(s.id), "code": s.code, "name": s.name}


@command("p2p.update_supplier", stage="draft", doc_type="supplier")
def update_supplier(ctx: Ctx, inp: S.UpdateSupplier) -> dict[str, Any]:
    """Change a supplier's details. Bank details change only through set_supplier_bank."""
    s = ps.supplier(ctx, inp.supplier_id, lock=True)
    data = inp.model_dump(exclude_unset=True, exclude={"supplier_id"})
    if not data:
        raise InvalidInput("nothing to change")
    if "pan" in data and s.gstin and data["pan"] and data["pan"] != s.gstin[2:12]:
        raise InvalidInput("the PAN does not match the one inside the GSTIN")
    if "tds_section" in data:
        sec = data["tds_section"]
        if sec == "none":
            data["tds_section"] = None
        elif sec and sec not in ctx.config.purchasing.tds:
            raise InvalidInput(f"TDS section {sec} is not set up in the purchasing settings")
    if data.get("udyam_no"):
        data["msme"] = True
    for k, v in data.items():
        setattr(s, k, str(v) if k == "email" and v else v)
    return {"id": str(s.id), "code": s.code, "changed": sorted(data)}


def _bank_title(ctx: Ctx, inp: S.SetSupplierBank) -> str:
    s = ctx.session.get(Supplier, inp.supplier_id)
    return f"Change the bank account {s.name if s else 'a supplier'} is paid to"


def _bank_vars(ctx: Ctx, inp: S.SetSupplierBank) -> dict[str, Any]:
    s = ps.supplier(ctx, inp.supplier_id)
    return {"first_time": s.bank_account is None, "has_open_bills": _open_bills(ctx, s.id) > 0}


def _open_bills(ctx: Ctx, sid: uuid.UUID) -> int:
    return int(
        ctx.session.execute(
            select(func.count())
            .select_from(PurchaseBill)
            .where(PurchaseBill.supplier_id == sid, PurchaseBill.status.in_(ps.OPEN_BILL))
        ).scalar_one()
    )


@command(
    "p2p.set_supplier_bank",
    stage="commit",
    effect="destructive",
    doc_type="supplier",
    rule_vars=_bank_vars,
    title=_bank_title,
)
def set_supplier_bank(ctx: Ctx, inp: S.SetSupplierBank) -> dict[str, Any]:
    """Set or change the bank account a supplier is paid to, with how it was confirmed."""
    s = ps.supplier(ctx, inp.supplier_id, lock=True)
    if s.bank_account == inp.account_number and s.bank_ifsc == inp.ifsc:
        raise InvalidState("those are already the supplier's bank details")
    before = ps.paid_to(s)
    s.bank_name = inp.bank_name
    s.bank_account = inp.account_number
    s.bank_ifsc = inp.ifsc
    s.bank_changed_at = ctx.now
    s.bank_changed_by = ctx.actor.key
    note = f"{ctx.today.isoformat()}: bank set to {ps.paid_to(s)}; confirmed by {inp.confirmed_how}; {inp.reason}"
    s.extra = {**s.extra, "bank_history": [*s.extra.get("bank_history", []), note][-10:]}
    return {"id": str(s.id), "code": s.code, "before": before, "now": ps.paid_to(s)}


# ------------------------------------------------------------------ purchase orders


def _price(ctx: Ctx, s: Supplier, qty: Decimal, rate: Decimal, gst_rate: Decimal) -> LineTax:
    if not s.gstin:
        gst_rate = Z  # an unregistered supplier charges no GST
    return line_tax(qty, rate, Z, gst_rate, ps.intra_state(ctx, s.state_code))


def _po_amount(ctx: Ctx, inp: S.CreatePurchaseOrder) -> Decimal | None:
    try:
        s = ps.supplier(ctx, inp.supplier_id)
        taxes = [_price(ctx, s, ln.qty, ln.rate, _item(ctx, ln.item_id, ln.sku).gst_rate) for ln in inp.lines]
    except (NotFound, InvalidInput):
        return None
    return totals(taxes, ctx.config.gst.round_grand_total).grand_total


def _po_title(ctx: Ctx, inp: Any) -> str:
    po = ctx.session.get(PurchaseOrder, inp.po_id) if hasattr(inp, "po_id") else None
    sid = po.supplier_id if po else getattr(inp, "supplier_id", None)
    s = ctx.session.get(Supplier, sid) if sid else None
    who = s.name if s else "a supplier"
    if po:
        return f"Purchase order {po.number} to {who}"
    return f"Purchase order to {who}"


@command("p2p.create_purchase_order", stage="draft", doc_type="purchase_order", amount=_po_amount, title=_po_title)
def create_purchase_order(ctx: Ctx, inp: S.CreatePurchaseOrder) -> dict[str, Any]:
    """Draft a purchase order. Nothing is sent or committed until it is submitted."""
    ps.require_enabled(ctx)
    s = ps.supplier(ctx, inp.supplier_id)
    if not s.is_active:
        raise InvalidState(f"supplier {s.code} is inactive")
    on = inp.date or ctx.today
    if on > ctx.today:
        raise InvalidInput("a purchase order cannot be dated in the future")
    if inp.expected_date and inp.expected_date < on:
        raise InvalidInput("the expected date is before the order date")
    wh_id = None
    if ctx.config.inventory.enabled:
        from ..inv import service as stock

        wh_id = stock.warehouse(ctx, inp.warehouse).id
    elif inp.warehouse:
        raise InvalidInput("this company keeps no stock, so an order has no warehouse")
    po = PurchaseOrder(
        tenant_id=ctx.tenant_id,
        number=next_number(ctx, "purchase_order", on),
        date=on,
        supplier_id=s.id,
        expected_date=inp.expected_date,
        warehouse_id=wh_id,
        place_of_supply=ctx.config.company.state_code,
        notes=inp.notes,
        source=inp.source,
        created_by=ctx.actor.key,
    )
    taxes: list[LineTax] = []
    seen: set[uuid.UUID] = set()
    for i, ln in enumerate(inp.lines, start=1):
        it = _item(ctx, ln.item_id, ln.sku)
        if it.id in seen:
            raise InvalidInput(f"line {i}: {it.sku} is already on this order; combine the lines")
        seen.add(it.id)
        tax = _price(ctx, s, ln.qty, ln.rate, it.gst_rate)
        taxes.append(tax)
        po.lines.append(
            PurchaseOrderLine(
                tenant_id=ctx.tenant_id,
                line_no=i,
                item_id=it.id,
                description=ln.description or it.name,
                hsn=it.hsn,
                qty=ln.qty,
                rate=ln.rate,
                gst_rate=it.gst_rate if s.gstin else Z,
                taxable=tax.taxable,
                cgst=tax.cgst,
                sgst=tax.sgst,
                igst=tax.igst,
            )
        )
    t = totals(taxes, ctx.config.gst.round_grand_total)
    po.subtotal, po.cgst, po.sgst, po.igst = t.subtotal, t.cgst, t.sgst, t.igst
    po.round_off, po.grand_total = t.round_off, t.grand_total
    ctx.session.add(po)
    ctx.session.flush()
    return {"id": str(po.id), "number": po.number, "status": po.status, "grand_total": str(po.grand_total)}


def _po_vars(ctx: Ctx, inp: S.PORef) -> dict[str, Any]:
    po = _get(ctx, PurchaseOrder, inp.po_id, "purchase order")
    earlier = ctx.session.execute(
        select(func.count())
        .select_from(PurchaseOrder)
        .where(
            PurchaseOrder.supplier_id == po.supplier_id,
            PurchaseOrder.id != po.id,
            PurchaseOrder.status.not_in(("draft", "cancelled")),
        )
    ).scalar_one()
    return {"grand_total": po.grand_total, "first_order": earlier == 0, "lines": len(po.lines)}


@command(
    "p2p.submit_purchase_order",
    stage="commit",
    doc_type="purchase_order",
    rule_vars=_po_vars,
    amount=lambda ctx, inp: _get(ctx, PurchaseOrder, inp.po_id, "purchase order").grand_total,
    title=_po_title,
)
def submit_purchase_order(ctx: Ctx, inp: S.PORef) -> dict[str, Any]:
    """Place a draft order with the supplier: goods can then be received and billed against it."""
    po = _get(ctx, PurchaseOrder, inp.po_id, "purchase order", lock=True)
    if po.status != "draft":
        raise InvalidState(f"{po.number} is {po.status}, not draft")
    s = ps.supplier(ctx, po.supplier_id)
    if not s.is_active:
        raise InvalidState(f"supplier {s.code} is inactive")
    po.status = "open"
    return {"id": str(po.id), "number": po.number, "status": po.status, "grand_total": str(po.grand_total)}


@command("p2p.cancel_purchase_order", stage="commit", effect="destructive", doc_type="purchase_order")
def cancel_purchase_order(ctx: Ctx, inp: S.CancelPurchaseOrder) -> dict[str, Any]:
    """Cancel an order nothing has been received or billed against."""
    po = _get(ctx, PurchaseOrder, inp.po_id, "purchase order", lock=True)
    if po.status in ("cancelled", "closed"):
        raise InvalidState(f"{po.number} is already {po.status}")
    if any(ln.received_qty > 0 or ln.billed_qty > 0 for ln in po.lines):
        raise InvalidState(f"{po.number} has receipts or bills; close it instead")
    po.status = "cancelled"
    po.notes = (po.notes + "\n" if po.notes else "") + f"Cancelled: {inp.reason}"
    return {"id": str(po.id), "number": po.number, "status": po.status}


@command("p2p.close_purchase_order", stage="commit", doc_type="purchase_order")
def close_purchase_order(ctx: Ctx, inp: S.CancelPurchaseOrder) -> dict[str, Any]:
    """Close an order early: what has not arrived is no longer expected."""
    po = _get(ctx, PurchaseOrder, inp.po_id, "purchase order", lock=True)
    if po.status not in OPEN_PO:
        raise InvalidState(f"{po.number} is {po.status}")
    po.status = "closed"
    po.notes = (po.notes + "\n" if po.notes else "") + f"Closed: {inp.reason}"
    return {"id": str(po.id), "number": po.number, "status": po.status}


def refresh_po(ctx: Ctx, po: PurchaseOrder) -> None:
    if po.status in ("draft", "cancelled", "closed"):
        return
    got = []
    for ln in po.lines:
        it = ctx.session.get(Item, ln.item_id)
        # Goods sent back after billing came back off the order through a debit note.
        billed = ln.billed_qty - ln.returned_qty
        done = ln.received_qty - ln.returned_qty if (it is not None and _stocked(ctx, it)) else billed
        got.append((done, ln))
    if all(d >= ln.qty for d, ln in got):
        po.status = "closed" if all(ln.billed_qty - ln.returned_qty >= ln.qty for _, ln in got) else "received"
    elif any(d > 0 for d, _ in got):
        po.status = "partly_received"
    else:
        po.status = "open"


# ------------------------------------------------------------------ goods receipts


def _receive_title(ctx: Ctx, inp: S.ReceiveGoods) -> str:
    po = ctx.session.get(PurchaseOrder, inp.po_id)
    return f"Receive goods against {po.number}" if po else "Receive goods"


def _receive_value(ctx: Ctx, inp: S.ReceiveGoods) -> Decimal | None:
    po = ctx.session.get(PurchaseOrder, inp.po_id)
    if po is None:
        return None
    by_id = {ln.id: ln for ln in po.lines}
    total = Z
    for r in inp.lines:
        pl = by_id.get(r.po_line_id) if r.po_line_id else None
        if pl is None and r.sku:
            it = ctx.session.execute(select(Item).where(Item.sku == r.sku)).scalar_one_or_none()
            pl = next((x for x in po.lines if it and x.item_id == it.id), None)
        if pl is not None:
            total += ps.money(r.qty * pl.rate)
    return total


@command(
    "p2p.receive_goods",
    stage="commit",
    doc_type="goods_receipt",
    amount=_receive_value,
    title=_receive_title,
)
def receive_goods(ctx: Ctx, inp: S.ReceiveGoods) -> dict[str, Any]:
    """Record goods that arrived against an order and move them into stock at the order rate."""
    ps.require_enabled(ctx)
    if not ctx.config.inventory.enabled:
        raise InvalidState("this company keeps no stock; bill services and goods straight against the order")
    from ..inv import commands as inv_cmd
    from ..inv import schemas as inv_s
    from ..inv import service as stock

    po = _get(ctx, PurchaseOrder, inp.po_id, "purchase order", lock=True)
    if po.status not in ("open", "partly_received"):
        raise InvalidState(f"{po.number} is {po.status}; goods can be received only against an open order")
    on = inp.date or ctx.today
    if on > ctx.today or on < po.date:
        raise InvalidInput("the receipt date must be between the order date and today")
    s = ps.supplier(ctx, po.supplier_id)
    wh = stock.warehouse(ctx, inp.warehouse) if inp.warehouse else None
    if wh is None:
        from ..inv.models import Warehouse

        wh = ctx.session.get(Warehouse, po.warehouse_id) if po.warehouse_id else stock.warehouse(ctx, None)
        assert wh is not None
    tol = ctx.config.purchasing.qty_tolerance_pct
    by_id = {ln.id: ln for ln in po.lines}
    picked: list[tuple[PurchaseOrderLine, Item, S.ReceiveLineIn]] = []
    for i, r in enumerate(inp.lines, start=1):
        if r.po_line_id:
            pl = by_id.get(r.po_line_id)
            if pl is None:
                raise InvalidInput(f"line {i}: that line is not on {po.number}")
        else:
            it = _item(ctx, None, r.sku)
            pl = next((x for x in po.lines if x.item_id == it.id), None)
            if pl is None:
                raise InvalidInput(f"line {i}: {r.sku} is not on {po.number}")
        it = ctx.session.get(Item, pl.item_id)
        assert it is not None
        if not _stocked(ctx, it):
            raise InvalidInput(f"line {i}: {it.sku} is not a stocked item; bill it straight against the order")
        if any(p is pl for p, _, _ in picked):
            raise InvalidInput(f"line {i}: {it.sku} appears twice; combine the lines")
        kept = pl.received_qty - pl.returned_qty
        room = pl.qty * (1 + tol / 100) - kept
        if r.qty > room:
            raise InvalidInput(
                f"line {i}: {it.sku} ordered {pl.qty:g}, already received {kept:g}; {r.qty:g} more is above the order"
            )
        picked.append((pl, it, r))
    entry = inv_cmd.create_stock_entry(
        ctx,
        inv_s.CreateStockEntry(
            kind="receipt",
            purpose="purchase",
            date=on,
            warehouse=wh.code,
            supplier=s.name[:200],
            reference=po.number,
            lines=[
                inv_s.EntryLineIn(
                    item_id=it.id,
                    qty=r.qty,
                    rate=pl.rate,
                    batch_no=r.batch_no,
                    mfg_date=r.mfg_date,
                    expiry_date=r.expiry_date,
                )
                for pl, it, r in picked
            ],
        ),
    )
    posted = inv_cmd.submit_stock_entry(ctx, inv_s.EntryRef(entry_id=uuid.UUID(entry["id"])))
    grn = GoodsReceipt(
        tenant_id=ctx.tenant_id,
        number=next_number(ctx, "goods_receipt", on),
        date=on,
        po_id=po.id,
        supplier_id=s.id,
        stock_entry_id=uuid.UUID(entry["id"]),
        supplier_challan=inp.supplier_challan,
        created_by=ctx.actor.key,
    )
    total = Z
    for n, (pl, it, r) in enumerate(picked, start=1):
        value = ps.money(r.qty * pl.rate)
        grn.lines.append(
            GoodsReceiptLine(
                tenant_id=ctx.tenant_id,
                line_no=n,
                po_line_id=pl.id,
                item_id=it.id,
                qty=r.qty,
                rate=pl.rate,
                value=value,
                batch_no=r.batch_no,
            )
        )
        pl.received_qty += r.qty
        pl.received_value += value
        total += value
    grn.value = total
    ctx.session.add(grn)
    refresh_po(ctx, po)
    ctx.session.flush()
    from ..inv.models import InspectionLot

    lots = list(
        ctx.session.execute(
            select(InspectionLot).where(InspectionLot.stock_entry_id == uuid.UUID(entry["id"]))
        ).scalars()
    )
    for lot in lots:
        lot.receipt_id = grn.id
    return {
        "id": str(grn.id),
        "number": grn.number,
        "order": po.number,
        "order_status": po.status,
        "stock_entry": entry["number"],
        "value": str(posted.get("value", total)),
        "inspection_lots": [lot.number for lot in lots],
    }


# ------------------------------------------------------------------ supplier bills


def _billable(ctx: Ctx, pl: PurchaseOrderLine, it: Item) -> Decimal:
    """Quantity that can still be billed: received and not billed for stock, ordered and not
    billed for anything else."""
    have = pl.received_qty if _stocked(ctx, it) else pl.qty
    return have - pl.billed_qty


def evaluate(ctx: Ctx, bill: PurchaseBill) -> dict[str, Any]:
    """The three-way match of a bill against its order and receipts, as things stand now."""
    s = ps.supplier(ctx, bill.supplier_id)
    tol = ctx.config.purchasing.price_tolerance_pct
    exceptions: list[dict[str, Any]] = []
    order_lines = 0
    for ln in bill.lines:
        if ln.receipt_id is not None:  # a landed cost on goods already received
            continue
        if ln.po_line_id is None:
            it = ctx.session.get(Item, ln.item_id) if ln.item_id else None
            if bill.po_id is not None:
                exceptions.append(
                    {"line": ln.line_no, "kind": "not_on_order", "text": f"{ln.description} is not on the order"}
                )
            elif it is not None and _stocked(ctx, it):
                exceptions.append(
                    {
                        "line": ln.line_no,
                        "kind": "no_receipt",
                        "text": f"{it.sku} is a stocked item billed with no order or goods receipt",
                    }
                )
            continue
        order_lines += 1
        pl = ctx.session.get(PurchaseOrderLine, ln.po_line_id)
        assert pl is not None
        it = ctx.session.get(Item, pl.item_id)
        assert it is not None
        can = _billable(ctx, pl, it)
        if ln.qty > can:
            what = "received" if _stocked(ctx, it) else "ordered"
            exceptions.append(
                {
                    "line": ln.line_no,
                    "kind": "qty",
                    "text": f"{it.sku}: billed {ln.qty:g} but only {max(can, Z):g} {what} and not yet billed",
                    "billed": str(ln.qty),
                    "billable": str(max(can, Z)),
                }
            )
        if pl.rate > 0 and ln.rate > pl.rate * (1 + tol / 100):
            pct = (ln.rate - pl.rate) / pl.rate * 100
            exceptions.append(
                {
                    "line": ln.line_no,
                    "kind": "price",
                    "text": f"{it.sku}: rate {ln.rate:g} is {pct:.1f}% above the order rate {pl.rate:g}",
                    "order_rate": str(pl.rate),
                    "bill_rate": str(ln.rate),
                    "pct": str(pct.quantize(Decimal("0.1"))),
                }
            )
        if s.gstin and ln.gst_rate != pl.gst_rate:
            exceptions.append(
                {
                    "line": ln.line_no,
                    "kind": "gst_rate",
                    "text": f"{it.sku}: GST charged at {ln.gst_rate:g}% but the order says {pl.gst_rate:g}%",
                }
            )
    stated = bill.match.get("stated_total") if bill.match else None
    if stated is not None and abs(Decimal(stated) - bill.grand_total) > 1:
        exceptions.append(
            {
                "line": None,
                "kind": "total",
                "text": f"the supplier's total {inr(Decimal(stated))} differs from the lines' {inr(bill.grand_total)}",
            }
        )
    status = "no_order" if order_lines == 0 and bill.po_id is None else ("exceptions" if exceptions else "matched")
    out: dict[str, Any] = {"status": status, "exceptions": exceptions, "checked_on": ctx.today.isoformat()}
    if stated is not None:
        out["stated_total"] = stated
    return out


def _grni(ctx: Ctx, ln: PurchaseBillLine) -> Decimal:
    """What this line clears from goods received not invoiced, at the order rate."""
    if ln.po_line_id is None:
        return Z
    pl = ctx.session.get(PurchaseOrderLine, ln.po_line_id)
    assert pl is not None
    it = ctx.session.get(Item, pl.item_id)
    if it is None or not _stocked(ctx, it):
        return Z
    qty = min(ln.qty, max(pl.received_qty - pl.billed_qty, Z))
    if qty >= pl.received_qty - pl.billed_qty:
        return max(pl.received_value - pl.billed_value, Z)  # the last of it clears exactly what is left
    return ps.money(qty * pl.rate)


def _landed(ctx: Ctx, bill: PurchaseBill, ln: PurchaseBillLine) -> tuple[Decimal, Decimal]:
    """Spread a landed cost over a receipt's lines by value. What is still on hand from that
    receipt takes its share into stock (raising its unit cost); the share of goods already
    sold or used goes to cost of goods sold. Returns (to inventory, to cost of goods sold)."""
    from ..inv import service as stock
    from ..inv.models import StockEntry, StockLot, StockMove, Warehouse

    grn = _get(ctx, GoodsReceipt, ln.receipt_id, "goods receipt")  # type: ignore[arg-type]
    entry = ctx.session.get(StockEntry, grn.stock_entry_id)
    assert entry is not None and entry.to_warehouse_id is not None
    wh = ctx.session.get(Warehouse, entry.to_warehouse_id)
    assert wh is not None
    base = sum((g.value for g in grn.lines), Z)
    if base <= 0:
        raise InvalidState(f"{grn.number} has no value to spread a landed cost over")
    left, on_hand_total = ln.taxable, Z
    detail: list[dict[str, str]] = []
    moves: list[dict[str, str]] = []
    for k, g in enumerate(grn.lines):
        share = left if k == len(grn.lines) - 1 else ps.money(ln.taxable * g.value / base)
        left -= share
        it = ctx.session.get(Item, g.item_id)
        assert it is not None
        lots = list(
            ctx.session.execute(
                select(StockLot)
                .join(StockMove, StockMove.id == StockLot.move_id)
                .where(
                    StockMove.source_type == "stock_entry",
                    StockMove.source_id == grn.stock_entry_id,
                    StockMove.item_id == g.item_id,
                    StockMove.qty > 0,
                )
                .with_for_update(of=StockLot)
            ).scalars()
        )
        qty_in = sum((lot.qty_in for lot in lots), Z)
        parts = []
        on_hand = Z
        for lot in lots:
            part = ps.money(share * lot.qty_in / qty_in) if qty_in else Z
            here = ps.money(part * lot.qty_left / lot.qty_in) if lot.qty_in else Z
            parts.append((lot, here))
            on_hand += here
        if on_hand > 0:
            moves += stock.revalue(
                ctx, on=bill.date, item=it, wh=wh, parts=parts, src=stock.Source("landed_cost", bill.id, ln.id)
            )
        on_hand_total += on_hand
        detail.append({"item": it.sku, "share": str(share), "on_hand": str(on_hand), "sold": str(share - on_hand)})
    ln.landed = {"receipt": grn.number, "lines": detail, "moves": moves}
    return on_hand_total, ln.taxable - on_hand_total


def _bill_title(ctx: Ctx, inp: Any) -> str:
    bill = ctx.session.get(PurchaseBill, inp.bill_id) if hasattr(inp, "bill_id") else None
    sid = bill.supplier_id if bill else getattr(inp, "supplier_id", None)
    s = ctx.session.get(Supplier, sid) if sid else None
    who = s.name if s else "a supplier"
    no = bill.supplier_invoice_no if bill else getattr(inp, "supplier_invoice_no", "")
    return f"Bill {no} from {who}"


@command("p2p.create_bill", stage="draft", doc_type="purchase_bill", title=_bill_title)
def create_bill(ctx: Ctx, inp: S.CreateBill) -> dict[str, Any]:
    """Draft a supplier's bill and check it against the order and what was received."""
    ps.require_enabled(ctx)
    s = ps.supplier(ctx, inp.supplier_id)
    on = inp.date or ctx.today
    if inp.supplier_invoice_date > ctx.today:
        raise InvalidInput("the supplier's invoice date is in the future")
    if on > ctx.today or on < inp.supplier_invoice_date:
        raise InvalidInput("the booking date must be between the invoice date and today")
    key = number_key(inp.supplier_invoice_no)
    if not key:
        raise InvalidInput("the invoice number has no letters or digits")
    clash = ctx.session.execute(
        select(PurchaseBill.number).where(
            PurchaseBill.supplier_id == s.id,
            PurchaseBill.supplier_invoice_key == key,
            PurchaseBill.status != "cancelled",
        )
    ).scalar_one_or_none()
    if clash:
        raise InvalidState(f"{s.name}'s invoice {inp.supplier_invoice_no} is already booked as {clash}")
    po = None
    if inp.po_id:
        po = _get(ctx, PurchaseOrder, inp.po_id, "purchase order")
        if po.supplier_id != s.id:
            raise InvalidInput(f"{po.number} is to another supplier")
        if po.status in ("draft", "cancelled"):
            raise InvalidState(f"{po.number} is {po.status}")
    intra = ps.intra_state(ctx, s.state_code)
    taxed = bool(s.gstin) or inp.reverse_charge
    bill = PurchaseBill(
        tenant_id=ctx.tenant_id,
        number=next_number(ctx, "purchase_bill", on),
        supplier_id=s.id,
        supplier_invoice_no=inp.supplier_invoice_no,
        supplier_invoice_key=key,
        supplier_invoice_date=inp.supplier_invoice_date,
        date=on,
        due_date=on,
        po_id=po.id if po else None,
        place_of_supply=ctx.config.company.state_code,
        reverse_charge=inp.reverse_charge,
        itc_eligible=inp.itc_eligible,
        source=inp.source,
        notes=inp.notes,
        created_by=ctx.actor.key,
    )
    taxes: list[LineTax] = []
    for i, ln in enumerate(inp.lines, start=1):
        po_line_id = item_id = receipt_id = None
        account = None
        if ln.po_line_id or (ln.sku and po is not None):
            if po is None:
                raise InvalidInput(f"line {i}: give po_id for lines against an order")
            if ln.po_line_id:
                pl = next((x for x in po.lines if x.id == ln.po_line_id), None)
            else:
                it0 = _item(ctx, None, ln.sku)
                pl = next((x for x in po.lines if x.item_id == it0.id), None)
            if pl is None:
                if ln.po_line_id:
                    raise InvalidInput(f"line {i}: that line is not on {po.number}")
                it = _item(ctx, None, ln.sku)
                item_id, desc, hsn, gst_rate = it.id, ln.description or it.name, it.hsn, it.gst_rate
            else:
                if any(x.po_line_id == pl.id for x in bill.lines):
                    raise InvalidInput(f"line {i}: that order line is already on this bill; combine the lines")
                it = ctx.session.get(Item, pl.item_id)
                assert it is not None
                po_line_id, item_id = pl.id, it.id
                desc, hsn = ln.description or pl.description, pl.hsn
                gst_rate = ln.gst_rate if ln.gst_rate is not None else (pl.gst_rate if s.gstin else it.gst_rate)
        elif ln.receipt_id:
            if not ctx.config.inventory.enabled:
                raise InvalidInput(f"line {i}: this company keeps no stock; bill freight to an expense account")
            grn = _get(ctx, GoodsReceipt, ln.receipt_id, "goods receipt")
            receipt_id = grn.id
            desc, hsn = ln.description or f"Freight and handling on {grn.number}", ln.hsn or ""
            gst_rate = ln.gst_rate if ln.gst_rate is not None else Z
        elif ln.sku:
            it = _item(ctx, None, ln.sku)
            item_id, desc, hsn = it.id, ln.description or it.name, it.hsn
            gst_rate = ln.gst_rate if ln.gst_rate is not None else it.gst_rate
        else:
            acct = ctx.session.execute(select(Account).where(Account.code == ln.account)).scalar_one_or_none()
            if acct is None or not acct.is_active:
                raise InvalidInput(f"line {i}: account {ln.account} not found")
            m = ctx.config.coa.mapping
            if acct.code in {m[k] for k in CONTROL_KEYS if k in m} or acct.type not in ("expense", "asset"):
                raise InvalidInput(f"line {i}: bill an expense or asset account, not {acct.code} {acct.name}")
            if ctx.config.assets.enabled and acct.code in {
                a for c in ctx.config.assets.classes.values() for a in (c.asset_account, c.depreciation_account)
            }:
                clearing = m.get("asset_clearing", "the asset clearing account")
                raise InvalidInput(
                    f"line {i}: {acct.code} is kept by the fixed asset register; bill the purchase to {clearing} "
                    "and capitalise the asset from there"
                )
            account = acct.code
            if ln.cost_centre:
                if acct.type != "expense":
                    raise InvalidInput(f"line {i}: cost centres go on expense lines, not on {acct.code} {acct.name}")
                gl.check_cost_centres(ctx, [(acct.code, acct.type, ln.cost_centre)])
            desc, hsn = ln.description or acct.name, ln.hsn or ""
            gst_rate = ln.gst_rate if ln.gst_rate is not None else Z
        if not taxed:
            gst_rate = Z
        else:
            _check_gst_rate(ctx, gst_rate)
        tax = line_tax(ln.qty, ln.rate, Z, gst_rate, intra)
        taxes.append(tax)
        bill.lines.append(
            PurchaseBillLine(
                tenant_id=ctx.tenant_id,
                line_no=i,
                po_line_id=po_line_id,
                receipt_id=receipt_id,
                item_id=item_id,
                account_code=account,
                cost_centre=ln.cost_centre if account else None,
                description=desc[:300],
                hsn=hsn,
                qty=ln.qty,
                rate=ln.rate,
                gst_rate=gst_rate,
                taxable=tax.taxable,
                cgst=tax.cgst,
                sgst=tax.sgst,
                igst=tax.igst,
            )
        )
    _fill_totals(ctx, bill, taxes)
    ctx.session.add(bill)
    ctx.session.flush()
    bill.match = {"stated_total": str(inp.stated_total)} if inp.stated_total is not None else {}
    bill.match = evaluate(ctx, bill)
    _fill_tds_and_due(ctx, bill, s, ps.section_for(ctx, s, inp.tds_section))
    return _bill_result(bill)


def _fill_totals(ctx: Ctx, bill: PurchaseBill, taxes: list[LineTax]) -> None:
    t = totals(taxes, ctx.config.gst.round_grand_total)
    bill.subtotal, bill.cgst, bill.sgst, bill.igst = t.subtotal, t.cgst, t.sgst, t.igst
    if bill.reverse_charge:
        # The supplier's invoice carries no tax; this company pays it straight to the government.
        raw = t.subtotal
        grand = raw.quantize(ps.RUPEE) if ctx.config.gst.round_grand_total else raw
        bill.round_off, bill.grand_total = grand - raw, grand
    else:
        bill.round_off, bill.grand_total = t.round_off, t.grand_total


def _accepted_on(ctx: Ctx, bill: PurchaseBill) -> dt.date:
    last = None
    if bill.po_id:
        last = ctx.session.execute(
            select(func.max(GoodsReceipt.date)).where(GoodsReceipt.po_id == bill.po_id)
        ).scalar_one_or_none()
    return max(bill.supplier_invoice_date, last) if last else bill.supplier_invoice_date


def _fill_tds_and_due(ctx: Ctx, bill: PurchaseBill, s: Supplier, section: str | None) -> None:
    t = ps.tds_for(ctx, s, section, bill.subtotal, bill.date, exclude=bill.id)
    bill.tds_section, bill.tds_rate = t.section, t.rate
    bill.tds_base, bill.tds_amount = ps.money(t.base), ps.money(t.amount)
    bill.tds_note = t.note[:300]
    bill.payable = bill.grand_total - bill.tds_amount
    bill.due_date = ps.due_date(ctx, s, bill.supplier_invoice_date, _accepted_on(ctx, bill))


def _bill_result(bill: PurchaseBill) -> dict[str, Any]:
    return {
        "id": str(bill.id),
        "number": bill.number,
        "status": bill.status,
        "grand_total": str(bill.grand_total),
        "tds_amount": str(bill.tds_amount),
        "payable": str(bill.payable),
        "due_date": bill.due_date.isoformat(),
        "match": bill.match.get("status"),
        "exceptions": [e["text"] for e in bill.match.get("exceptions", [])],
    }


def _bill_vars(ctx: Ctx, inp: S.BillRef) -> dict[str, Any]:
    bill = _get(ctx, PurchaseBill, inp.bill_id, "bill")
    m = evaluate(ctx, bill) if bill.status == "draft" else bill.match
    s = ps.supplier(ctx, bill.supplier_id)
    return {
        "grand_total": bill.grand_total,
        "exceptions": len(m.get("exceptions", [])),
        "has_order": bill.po_id is not None or any(ln.po_line_id for ln in bill.lines),
        "match_status": m.get("status", ""),
        "reverse_charge": bill.reverse_charge,
        "msme": s.msme,
    }


@command(
    "p2p.submit_bill",
    stage="commit",
    doc_type="purchase_bill",
    rule_vars=_bill_vars,
    amount=lambda ctx, inp: _get(ctx, PurchaseBill, inp.bill_id, "bill").grand_total,
    title=_bill_title,
)
def submit_bill(ctx: Ctx, inp: S.BillRef) -> dict[str, Any]:
    """Book a draft bill: posts it to the ledger, adds it to the purchase register and makes it payable."""
    ps.require_enabled(ctx)
    ps.ensure_accounts(ctx)
    bill = _get(ctx, PurchaseBill, inp.bill_id, "bill", lock=True)
    if bill.status != "draft":
        raise InvalidState(f"{bill.number} is {bill.status}, not draft")
    if bill.grand_total <= 0:
        raise InvalidState("a bill must be for a positive amount")
    s = ps.supplier(ctx, bill.supplier_id)
    stated = bill.match.get("stated_total")
    bill.match = evaluate(ctx, bill) | ({"stated_total": stated} if stated is not None else {})
    _fill_tds_and_due(ctx, bill, s, bill.tds_section if bill.tds_section else None)
    m = ctx.config.coa.mapping
    lines: list[gl.Line] = []
    po_lines: dict[uuid.UUID, PurchaseOrderLine] = {}
    for ln in bill.lines:
        if ln.po_line_id:
            pl = ctx.session.execute(
                select(PurchaseOrderLine).where(PurchaseOrderLine.id == ln.po_line_id).with_for_update()
            ).scalar_one()
            po_lines[pl.id] = pl
        ln.grni_value = _grni(ctx, ln)
        if ln.receipt_id is not None:
            on_hand, sold = _landed(ctx, bill, ln)
            lines.append(gl.Line(m["inventory"], debit=on_hand))
            lines.append(gl.Line(m["cogs"], debit=sold))
        elif ln.grni_value > 0:
            lines.append(gl.Line(m["grni"], debit=ln.grni_value))
            diff = ln.taxable - ln.grni_value
            if diff > 0:
                lines.append(gl.Line(m["price_variance"], debit=diff))
            elif diff < 0:
                lines.append(gl.Line(m["price_variance"], credit=-diff))
        else:
            lines.append(gl.Line(ln.account_code or m["purchases"], debit=ln.taxable, cost_centre=ln.cost_centre))
    tax = bill.cgst + bill.sgst + bill.igst
    if bill.itc_eligible:
        lines += [
            gl.Line(m["cgst_in"], debit=bill.cgst),
            gl.Line(m["sgst_in"], debit=bill.sgst),
            gl.Line(m["igst_in"], debit=bill.igst),
        ]
    elif tax > 0:
        lines.append(gl.Line(m["gst_not_claimable"], debit=tax))
    if bill.reverse_charge and tax > 0:
        lines.append(gl.Line(m["rcm_payable"], credit=tax))
    if bill.round_off > 0:
        lines.append(gl.Line(m["round_off"], debit=bill.round_off))
    elif bill.round_off < 0:
        lines.append(gl.Line(m["round_off"], credit=-bill.round_off))
    if bill.tds_amount > 0:
        lines.append(gl.Line(m["tds_payable"], credit=bill.tds_amount))
    lines.append(gl.Line(m["payable"], credit=bill.payable, party_type="supplier", party_id=s.id))
    memo = f"Bill {bill.number}: {s.name} invoice {bill.supplier_invoice_no}"
    if bill.tds_amount > 0:
        memo += f" (TDS {bill.tds_section} {inr(bill.tds_amount)})"
    je = gl.post(ctx, on=bill.date, memo=memo[:500], lines=lines, source_type="purchase_bill", source_id=str(bill.id))
    bill.journal_entry_id = je.id
    for ln in bill.lines:
        if ln.po_line_id:
            pl = po_lines[ln.po_line_id]
            pl.billed_qty += ln.qty
            pl.billed_value += ln.grni_value
    if bill.po_id:
        po = _get(ctx, PurchaseOrder, bill.po_id, "purchase order", lock=True)
        refresh_po(ctx, po)
    if s.gstin:
        bill.inward_id = _register(ctx, bill, s, je.id)
    bill.status = "unpaid"
    bill.outstanding = bill.payable
    return {**_bill_result(bill), "journal_entry": je.number}


def _register(ctx: Ctx, bill: PurchaseBill, s: Supplier, je_id: uuid.UUID) -> uuid.UUID:
    """Add the bill to the purchase register that GSTR-2B is matched against."""
    assert s.gstin is not None
    have = ctx.session.execute(
        select(InwardInvoice).where(
            InwardInvoice.supplier_gstin == s.gstin, InwardInvoice.number_key == bill.supplier_invoice_key
        )
    ).scalar_one_or_none()
    if have is not None:
        return have.id
    row = InwardInvoice(
        tenant_id=ctx.tenant_id,
        supplier_gstin=s.gstin,
        supplier_name=s.name,
        number=bill.supplier_invoice_no,
        number_key=bill.supplier_invoice_key,
        date=bill.supplier_invoice_date,
        place_of_supply=bill.place_of_supply,
        taxable=bill.subtotal,
        igst=bill.igst,
        cgst=bill.cgst,
        sgst=bill.sgst,
        total=bill.subtotal + bill.cgst + bill.sgst + bill.igst,
        reverse_charge=bill.reverse_charge,
        itc_eligible=bill.itc_eligible,
        reference=bill.number,
        journal_entry_id=je_id,
        created_by=ctx.actor.key,
    )
    ctx.session.add(row)
    ctx.session.flush()
    return row.id


@command(
    "p2p.cancel_bill",
    stage="commit",
    effect="destructive",
    doc_type="purchase_bill",
    amount=lambda ctx, inp: _get(ctx, PurchaseBill, inp.bill_id, "bill").grand_total,
    title=lambda ctx, inp: "Cancel " + _bill_title(ctx, inp).lower(),
)
def cancel_bill(ctx: Ctx, inp: S.CancelBill) -> dict[str, Any]:
    """Cancel a bill nothing has been paid against, by reversing its journal entry."""
    bill = _get(ctx, PurchaseBill, inp.bill_id, "bill", lock=True)
    from .models import SupplierDebitNote

    noted = ctx.session.execute(
        select(SupplierDebitNote.number).where(SupplierDebitNote.bill_id == bill.id).limit(1)
    ).scalar_one_or_none()
    if noted:
        raise InvalidState(f"{bill.number} has debit note {noted}; it can no longer be cancelled")
    if bill.status not in ("draft", "unpaid"):
        raise InvalidState(f"{bill.number} is {bill.status}; reverse its payments first")
    if bill.status == "unpaid" and bill.outstanding != bill.payable:
        raise InvalidState(f"{bill.number} has payments allocated")
    if bill.tds_deposit_id is not None:
        raise InvalidState(f"the TDS on {bill.number} has been paid to the government; raise a debit note instead")
    rev = None
    if bill.status == "unpaid":
        if bill.inward_id:
            in2b = ctx.session.execute(
                select(func.count()).select_from(Gstr2bLine).where(Gstr2bLine.inward_id == bill.inward_id)
            ).scalar_one()
            if in2b:
                raise InvalidState(f"{bill.number} is matched in a GSTR-2B statement; raise a debit note instead")
            inward_id, bill.inward_id = bill.inward_id, None
            ctx.session.flush()
            ctx.session.execute(
                delete(InwardInvoice).where(InwardInvoice.id == inward_id, InwardInvoice.reference == bill.number)
            )
        landed = [ln for ln in bill.lines if ln.receipt_id is not None and ln.landed.get("moves")]
        if landed:
            from ..inv import service as stock

            for ln in landed:
                stock.unrevalue(ctx, ln.landed["moves"], on=ctx.today, src=stock.Source("landed_cost", bill.id, ln.id))
        if bill.journal_entry_id:
            rev = gl.reverse(ctx, bill.journal_entry_id, on=ctx.today, memo=f"Cancel {bill.number}: {inp.reason}")
        for ln in bill.lines:
            if ln.po_line_id:
                pl = ctx.session.get(PurchaseOrderLine, ln.po_line_id)
                assert pl is not None
                pl.billed_qty -= ln.qty
                pl.billed_value -= ln.grni_value
        if bill.po_id:
            po = _get(ctx, PurchaseOrder, bill.po_id, "purchase order", lock=True)
            if po.status == "closed" and all(pl.billed_qty < pl.qty for pl in po.lines if pl.qty):
                po.status = "received"
            refresh_po(ctx, po)
    bill.status = "cancelled"
    bill.outstanding = Z
    bill.notes = (bill.notes + "\n" if bill.notes else "") + f"Cancelled: {inp.reason}"
    return {"id": str(bill.id), "number": bill.number, "status": bill.status, "reversal": rev.number if rev else None}


# ------------------------------------------------------------------ payments


def _pay(
    ctx: Ctx,
    s: Supplier,
    *,
    amount: Decimal,
    on: dt.date,
    mode: str,
    reference: str,
    plan: list[tuple[PurchaseBill, Decimal]],
) -> SupplierPayment:
    if mode in BANK_TRANSFER and not s.bank_account:
        raise InvalidState(f"{s.name} has no bank account on record; add it before paying by {mode.upper()}")
    if on > ctx.today:
        raise InvalidInput("a payment cannot be dated in the future")
    allocated = sum((a for _, a in plan), Z)
    pay = SupplierPayment(
        id=uuid.uuid4(),
        tenant_id=ctx.tenant_id,
        number=next_number(ctx, "supplier_payment", on),
        date=on,
        supplier_id=s.id,
        amount=amount,
        unallocated=amount - allocated,
        mode=mode,
        reference=reference,
        paid_to="cash" if mode == "cash" else ps.paid_to(s),
        created_by=ctx.actor.key,
    )
    for bill, amt in plan:
        pay.allocations.append(SupplierPaymentAllocation(tenant_id=ctx.tenant_id, bill_id=bill.id, amount=amt))
        bill.outstanding -= amt
        bill.status = "paid" if bill.outstanding == 0 else "partly_paid"
    m = ctx.config.coa.mapping
    je = gl.post(
        ctx,
        on=on,
        memo=f"Payment {pay.number} to {s.name}" + (f" ({reference})" if reference else ""),
        lines=[
            gl.Line(m["payable"], debit=amount, party_type="supplier", party_id=s.id),
            gl.Line(m["cash"] if mode == "cash" else m["bank"], credit=amount),
        ],
        source_type="supplier_payment",
        source_id=str(pay.id),
    )
    pay.journal_entry_id = je.id
    ctx.session.add(pay)
    ctx.session.flush()
    return pay


def _open_for(ctx: Ctx, sid: uuid.UUID) -> list[PurchaseBill]:
    return list(
        ctx.session.execute(
            select(PurchaseBill)
            .where(PurchaseBill.supplier_id == sid, PurchaseBill.status.in_(ps.OPEN_BILL))
            .order_by(PurchaseBill.due_date, PurchaseBill.number)
            .with_for_update()
        ).scalars()
    )


def _payment_vars(ctx: Ctx, inp: S.RecordSupplierPayment) -> dict[str, Any]:
    s = ps.supplier(ctx, inp.supplier_id)
    days = ps.bank_changed_days(ctx, s)
    return {
        "amount": inp.amount,
        "bank_changed_recently": ps.recently_changed(ctx, s),
        "bank_changed_days": days if days is not None else 9999,
        "msme": s.msme,
    }


@command(
    "p2p.record_payment",
    stage="commit",
    doc_type="supplier_payment",
    rule_vars=_payment_vars,
    amount=lambda ctx, inp: inp.amount,
    title=lambda ctx, inp: f"Record payment of {inr(inp.amount)} to {ps.supplier(ctx, inp.supplier_id).name}",
)
def record_payment(ctx: Ctx, inp: S.RecordSupplierPayment) -> dict[str, Any]:
    """Record money paid to a supplier and settle bills with it (earliest due first unless allocations are given)."""
    ps.require_enabled(ctx)
    ps.ensure_accounts(ctx)
    s = ps.supplier(ctx, inp.supplier_id, lock=True)
    bills = _open_for(ctx, s.id)
    by_id = {b.id: b for b in bills}
    plan: list[tuple[PurchaseBill, Decimal]] = []
    if inp.on_account:
        pass  # an advance: it stays unallocated until it is set against a bill
    elif inp.allocations:
        if sum((a.amount for a in inp.allocations), Z) > inp.amount:
            raise InvalidInput("allocations add up to more than the amount paid")
        for a in inp.allocations:
            b = by_id.get(a.bill_id)
            if b is None:
                raise InvalidInput("allocation to a bill that is not open for this supplier")
            if a.amount > b.outstanding:
                raise InvalidInput(f"allocation of {a.amount} exceeds {b.number} outstanding {b.outstanding}")
            plan.append((b, a.amount))
    else:
        left = inp.amount
        for b in bills:
            if left <= 0:
                break
            take = min(left, b.outstanding)
            plan.append((b, take))
            left -= take
    pay = _pay(ctx, s, amount=inp.amount, on=inp.date or ctx.today, mode=inp.mode, reference=inp.reference, plan=plan)
    return {
        "id": str(pay.id),
        "number": pay.number,
        "status": "posted",
        "allocated": str(inp.amount - pay.unallocated),
        "unallocated": str(pay.unallocated),
        "paid_to": pay.paid_to,
    }


def _bills(ctx: Ctx, ids: list[uuid.UUID]) -> list[PurchaseBill]:
    return list(ctx.session.execute(select(PurchaseBill).where(PurchaseBill.id.in_(ids))).scalars())


def _pay_bills_vars(ctx: Ctx, inp: S.PayBills) -> dict[str, Any]:
    bills = _bills(ctx, inp.bill_ids)
    sups = {b.supplier_id for b in bills}
    recent = any(ps.recently_changed(ctx, ps.supplier(ctx, sid)) for sid in sups)
    return {
        "amount": sum((b.outstanding for b in bills), Z),
        "suppliers": len(sups),
        "bank_changed_recently": recent,
        "bills": len(bills),
    }


def _pay_bills_title(ctx: Ctx, inp: S.PayBills) -> str:
    bills = _bills(ctx, inp.bill_ids)
    total = sum((b.outstanding for b in bills), Z)
    sups = {b.supplier_id for b in bills}
    return f"Pay {len(bills)} bill{'s' if len(bills) != 1 else ''} to {len(sups)} supplier{'s' if len(sups) != 1 else ''} ({inr(total)})"


@command(
    "p2p.pay_bills",
    stage="commit",
    doc_type="supplier_payment",
    rule_vars=_pay_bills_vars,
    amount=lambda ctx, inp: sum((b.outstanding for b in _bills(ctx, inp.bill_ids)), Z),
    title=_pay_bills_title,
)
def pay_bills(ctx: Ctx, inp: S.PayBills) -> dict[str, Any]:
    """Record a payment run: each bill paid in full, one payment per supplier, to the account on the supplier master."""
    ps.require_enabled(ctx)
    ps.ensure_accounts(ctx)
    if len(set(inp.bill_ids)) != len(inp.bill_ids):
        raise InvalidInput("a bill appears twice")
    bills = list(
        ctx.session.execute(
            select(PurchaseBill)
            .where(PurchaseBill.id.in_(inp.bill_ids))
            .order_by(PurchaseBill.supplier_id, PurchaseBill.due_date)
            .with_for_update()
        ).scalars()
    )
    if len(bills) != len(inp.bill_ids):
        raise NotFound("one or more bills not found")
    shut = [b.number for b in bills if b.status not in ps.OPEN_BILL]
    if shut:
        raise InvalidState(f"not open for payment: {', '.join(shut)}")
    on = inp.date or ctx.today
    groups: dict[uuid.UUID, list[PurchaseBill]] = {}
    for b in bills:
        groups.setdefault(b.supplier_id, []).append(b)
    out = []
    for sid, bs in groups.items():
        s = ps.supplier(ctx, sid, lock=True)
        total = sum((b.outstanding for b in bs), Z)
        ref = inp.reference or f"Bills {', '.join(b.supplier_invoice_no for b in bs)}"[:80]
        pay = _pay(
            ctx, s, amount=total, on=on, mode=inp.mode, reference=ref[:80], plan=[(b, b.outstanding) for b in bs]
        )
        out.append({"number": pay.number, "supplier": s.name, "amount": str(total), "paid_to": pay.paid_to})
    return {"status": "posted", "payments": out, "total": str(sum((Decimal(p["amount"]) for p in out), Z))}


# ------------------------------------------------------------------ TDS


def _period_bills(ctx: Ctx, period: str) -> list[PurchaseBill]:
    y, m = int(period[:4]), int(period[5:7])
    start = dt.date(y, m, 1)
    end = dt.date(y + (m == 12), m % 12 + 1, 1)
    return list(
        ctx.session.execute(
            select(PurchaseBill)
            .where(
                PurchaseBill.date >= start,
                PurchaseBill.date < end,
                PurchaseBill.tds_amount > 0,
                PurchaseBill.status.in_(("unpaid", "partly_paid", "paid")),
                PurchaseBill.tds_deposit_id.is_(None),
            )
            .with_for_update()
        ).scalars()
    )


@command(
    "p2p.deposit_tds",
    stage="commit",
    doc_type="tds_deposit",
    amount=lambda ctx, inp: sum((b.tds_amount for b in _period_bills(ctx, inp.period)), Z),
    title=lambda ctx, inp: f"Pay TDS deducted from suppliers in {inp.period}",
)
def deposit_tds(ctx: Ctx, inp: S.DepositTds) -> dict[str, Any]:
    """Record the month's TDS on supplier bills as paid to the government, with the challan."""
    ps.require_enabled(ctx)
    ps.ensure_accounts(ctx)
    on = inp.date or ctx.today
    if on > ctx.today:
        raise InvalidInput("a deposit cannot be dated in the future")
    if inp.period > on.strftime("%Y-%m"):
        raise InvalidInput("that month has not started yet")
    bills = _period_bills(ctx, inp.period)
    if not bills:
        raise InvalidState(f"no TDS on supplier bills is waiting to be paid for {inp.period}")
    by_section: dict[str, Decimal] = {}
    for b in bills:
        assert b.tds_section is not None
        by_section[b.tds_section] = by_section.get(b.tds_section, Z) + b.tds_amount
    total = sum(by_section.values(), Z)
    dep = TdsDeposit(
        id=uuid.uuid4(),
        tenant_id=ctx.tenant_id,
        number=next_number(ctx, "tds_deposit", on),
        period=inp.period,
        date=on,
        amount=total,
        challan=inp.challan,
        by_section={k: str(v) for k, v in sorted(by_section.items())},
        created_by=ctx.actor.key,
    )
    m = ctx.config.coa.mapping
    je = gl.post(
        ctx,
        on=on,
        memo=f"TDS on supplier bills for {inp.period}, challan {inp.challan}",
        lines=[gl.Line(m["tds_payable"], debit=total), gl.Line(m["bank"], credit=total)],
        source_type="tds_deposit",
        source_id=str(dep.id),
    )
    dep.journal_entry_id = je.id
    ctx.session.add(dep)
    ctx.session.flush()
    for b in bills:
        b.tds_deposit_id = dep.id
    due = ps.tds_due(ctx, inp.period)
    return {
        "id": str(dep.id),
        "number": dep.number,
        "amount": str(total),
        "by_section": dep.by_section,
        "bills": len(bills),
        "due": due.isoformat(),
        "late": on > due,
        "journal_entry": je.number,
    }
