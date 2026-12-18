"""Purchase returns, supplier debit notes and clearing of supplier credit.

* Purchase return: goods from a receipt go back to the supplier. Stock leaves at cost.
  The part not yet billed comes off goods received not invoiced at the order rate
  (Dr goods received not invoiced, Cr inventory, the difference to price variance) and the
  order line expects that quantity again. The part already billed gets a debit note on the
  bill it was billed on, oldest bill first.
* Supplier debit note: what the supplier owes back on a booked bill. Posting reverses the
  purchase and its input tax: Dr trade payables against the supplier, Cr inventory at cost
  for returned goods (the difference to price variance) or Cr the account the bill line went
  to, Cr input tax credit (or GST not claimable). Under reverse charge the tax was never owed
  to the supplier, so only the value comes off payables and the reverse-charge liability is
  reduced instead. The note is set against its own bill first; anything left stays with the
  supplier until it is set against another bill. A registered supplier's note also goes into
  the purchase register as a negative entry, so input tax claimed reflects it.
* Clearing: advances, unused payments and open debit notes are set against open bills.
  Both sides sit in trade payables for the same supplier, so clearing posts nothing.
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import select

from ...kernel.commands import command
from ...kernel.context import Ctx
from ...kernel.errors import InvalidInput, InvalidState
from ...kernel.numbering import next_number
from ..gst.models import InwardInvoice
from ..gst.recon import number_key
from ..ledger import service as gl
from ..o2c.gst import line_tax
from ..o2c.models import Item
from . import schemas as S
from . import service as ps
from .commands import _get, _stocked, refresh_po
from .models import (
    GoodsReceipt,
    GoodsReceiptLine,
    PurchaseBill,
    PurchaseBillLine,
    PurchaseOrder,
    PurchaseOrderLine,
    PurchaseReturn,
    PurchaseReturnLine,
    SupplierDebitNote,
    SupplierDebitNoteAllocation,
    SupplierDebitNoteLine,
    SupplierPayment,
    SupplierPaymentAllocation,
)

Z = Decimal("0")
BOOKED = ("unpaid", "partly_paid", "paid")


def _variance(lines: list[gl.Line], code: str, amount: Decimal) -> None:
    """``amount`` still to be credited to balance the entry: positive is a credit, negative a debit."""
    if amount > 0:
        lines.append(gl.Line(code, credit=amount))
    elif amount < 0:
        lines.append(gl.Line(code, debit=-amount))


def _settle(bill: PurchaseBill, amount: Decimal) -> None:
    bill.outstanding -= amount
    bill.status = "paid" if bill.outstanding == 0 else "partly_paid"


# ------------------------------------------------------------------ debit notes


class _Part:
    """One line of a debit note before it is posted."""

    def __init__(self, bl: PurchaseBillLine, qty: Decimal, taxable: Decimal, cost: Decimal | None) -> None:
        self.bl, self.qty, self.taxable, self.cost = bl, qty, taxable, cost


def _note(
    ctx: Ctx,
    bill: PurchaseBill,
    *,
    reason: str,
    parts: list[_Part],
    on: dt.date,
    supplier_note_no: str,
    notes: str,
    ret: PurchaseReturn | None = None,
) -> SupplierDebitNote:
    s = ps.supplier(ctx, bill.supplier_id)
    intra = ps.intra_state(ctx, s.state_code)
    m = ctx.config.coa.mapping
    note = SupplierDebitNote(
        id=uuid.uuid4(),
        tenant_id=ctx.tenant_id,
        number=next_number(ctx, "supplier_debit_note", on),
        date=on,
        supplier_id=s.id,
        bill_id=bill.id,
        return_id=ret.id if ret else None,
        reason=reason,
        supplier_note_no=supplier_note_no,
        notes=notes,
        subtotal=Z,
        cgst=Z,
        sgst=Z,
        igst=Z,
        created_by=ctx.actor.key,
    )
    credits: list[gl.Line] = []
    for k, p in enumerate(parts, start=1):
        bl = p.bl
        tax = line_tax(Decimal("1"), p.taxable, Z, bl.gst_rate, intra)
        note.lines.append(
            SupplierDebitNoteLine(
                tenant_id=ctx.tenant_id,
                line_no=k,
                bill_line_id=bl.id,
                description=bl.description,
                hsn=bl.hsn,
                qty=p.qty,
                rate=ps.money(p.taxable / p.qty) if p.qty else p.taxable,
                gst_rate=bl.gst_rate,
                taxable=tax.taxable,
                cgst=tax.cgst,
                sgst=tax.sgst,
                igst=tax.igst,
                cost=p.cost or Z,
            )
        )
        note.subtotal += tax.taxable
        note.cgst += tax.cgst
        note.sgst += tax.sgst
        note.igst += tax.igst
        if p.cost is not None:  # goods went back: they leave stock at what they cost
            credits.append(gl.Line(m["inventory"], credit=p.cost))
            _variance(credits, m["price_variance"], tax.taxable - p.cost)
            bl.debited_qty += p.qty
        elif bl.grni_value > 0:  # stocked goods kept at the order rate: the saving is a price variance
            credits.append(gl.Line(m["price_variance"], credit=tax.taxable))
        elif bl.receipt_id is not None:
            credits.append(gl.Line(m["cogs"], credit=tax.taxable))
        else:
            credits.append(gl.Line(bl.account_code or m["purchases"], credit=tax.taxable, cost_centre=bl.cost_centre))
        bl.debited_value += tax.taxable
    tax_total = note.cgst + note.sgst + note.igst
    note.amount = note.subtotal if bill.reverse_charge else note.subtotal + tax_total
    if note.amount <= 0:
        raise InvalidInput("a debit note must be for a positive amount")
    lines = [gl.Line(m["payable"], debit=note.amount, party_type="supplier", party_id=s.id), *credits]
    if bill.itc_eligible:
        lines += [
            gl.Line(m["cgst_in"], credit=note.cgst),
            gl.Line(m["sgst_in"], credit=note.sgst),
            gl.Line(m["igst_in"], credit=note.igst),
        ]
    elif tax_total > 0:
        lines.append(gl.Line(m["gst_not_claimable"], credit=tax_total))
    if bill.reverse_charge and tax_total > 0:
        lines.append(gl.Line(m["rcm_payable"], debit=tax_total))
    memo = f"Debit note {note.number} on {bill.number}: {s.name} invoice {bill.supplier_invoice_no} ({reason})"
    je = gl.post(ctx, on=on, memo=memo[:500], lines=lines, source_type="supplier_debit_note", source_id=str(note.id))
    note.journal_entry_id = je.id
    applied = min(note.amount, bill.outstanding) if bill.status in ps.OPEN_BILL else Z
    if applied > 0:
        note.allocations.append(
            SupplierDebitNoteAllocation(tenant_id=ctx.tenant_id, bill_id=bill.id, date=on, amount=applied)
        )
        _settle(bill, applied)
    note.unapplied = note.amount - applied
    note.status = "applied" if note.unapplied == 0 else "open"
    ctx.session.add(note)
    ctx.session.flush()
    if s.gstin:
        note.inward_id = _register(ctx, note, bill, s.gstin, s.name, je.id)
    return note


def _register(
    ctx: Ctx, note: SupplierDebitNote, bill: PurchaseBill, gstin: str, name: str, je_id: uuid.UUID
) -> uuid.UUID | None:
    """The supplier's credit note goes into the purchase register as a negative entry."""
    no = note.supplier_note_no or note.number
    key = number_key(no)
    have = ctx.session.execute(
        select(InwardInvoice.id).where(InwardInvoice.supplier_gstin == gstin, InwardInvoice.number_key == key)
    ).scalar_one_or_none()
    if have is not None or not key:
        return None
    row = InwardInvoice(
        tenant_id=ctx.tenant_id,
        supplier_gstin=gstin,
        supplier_name=name,
        number=no[:40],
        number_key=key,
        date=note.date,
        place_of_supply=bill.place_of_supply,
        taxable=-note.subtotal,
        igst=-note.igst,
        cgst=-note.cgst,
        sgst=-note.sgst,
        total=-(note.subtotal + note.cgst + note.sgst + note.igst),
        reverse_charge=bill.reverse_charge,
        itc_eligible=bill.itc_eligible,
        reference=note.number,
        journal_entry_id=je_id,
        notes=f"Credit note against invoice {bill.supplier_invoice_no}",
        created_by=ctx.actor.key,
    )
    ctx.session.add(row)
    ctx.session.flush()
    return row.id


def _left(bl: PurchaseBillLine) -> Decimal:
    return bl.taxable - bl.debited_value


def _note_value(ctx: Ctx, inp: S.RaiseDebitNote) -> Decimal:
    total = Z
    for ln in inp.lines:
        bl = ctx.session.get(PurchaseBillLine, ln.bill_line_id)
        if bl is not None:
            total += ps.money(ln.qty * ln.rate) * (1 + bl.gst_rate / 100)
    return ps.money(total)


def _note_title(ctx: Ctx, inp: S.RaiseDebitNote) -> str:
    bill = ctx.session.get(PurchaseBill, inp.bill_id)
    return f"Debit note on {bill.number} ({inp.reason})" if bill else "Debit note"


@command(
    "p2p.raise_debit_note",
    stage="commit",
    doc_type="supplier_debit_note",
    amount=_note_value,
    title=_note_title,
)
def raise_debit_note(ctx: Ctx, inp: S.RaiseDebitNote) -> dict[str, Any]:
    """Claim money back on a booked bill: a lower agreed price, a discount or another reduction."""
    ps.require_enabled(ctx)
    ps.ensure_accounts(ctx)
    bill = _get(ctx, PurchaseBill, inp.bill_id, "bill", lock=True)
    if bill.status not in BOOKED:
        raise InvalidState(f"{bill.number} is {bill.status}; a debit note is raised on a booked bill")
    on = inp.date or ctx.today
    if on > ctx.today or on < bill.date:
        raise InvalidInput("the debit note date must be between the bill date and today")
    by_id = {ln.id: ln for ln in bill.lines}
    parts: list[_Part] = []
    for i, ln in enumerate(inp.lines, start=1):
        bl = by_id.get(ln.bill_line_id)
        if bl is None:
            raise InvalidInput(f"line {i}: that line is not on {bill.number}")
        if any(p.bl is bl for p in parts):
            raise InvalidInput(f"line {i}: that bill line appears twice; combine the lines")
        if ln.qty > bl.qty:
            raise InvalidInput(f"line {i}: {bl.description} was billed for {bl.qty:g}, not {ln.qty:g}")
        value = ps.money(ln.qty * ln.rate)
        if value > _left(bl):
            raise InvalidInput(
                f"line {i}: {bl.description} has Rs {_left(bl):,.2f} left to reduce; Rs {value:,.2f} is more"
            )
        parts.append(_Part(bl, ln.qty, value, None))
    note = _note(
        ctx, bill, reason=inp.reason, parts=parts, on=on, supplier_note_no=inp.supplier_note_no, notes=inp.notes
    )
    return _note_result(note)


def _note_result(note: SupplierDebitNote) -> dict[str, Any]:
    return {
        "id": str(note.id),
        "number": note.number,
        "status": note.status,
        "amount": str(note.amount),
        "applied": str(note.amount - note.unapplied),
        "unapplied": str(note.unapplied),
    }


# ------------------------------------------------------------------ purchase returns


def _return_value(ctx: Ctx, inp: S.ReturnGoods) -> Decimal | None:
    total = Z
    for ln in inp.lines:
        gl_ = ctx.session.get(GoodsReceiptLine, ln.receipt_line_id)
        if gl_ is not None:
            total += ps.money(ln.qty * gl_.rate)
    return total


def _return_title(ctx: Ctx, inp: S.ReturnGoods) -> str:
    grn = ctx.session.get(GoodsReceipt, inp.receipt_id)
    return f"Return goods from {grn.number} to the supplier" if grn else "Return goods to a supplier"


@command(
    "p2p.return_goods",
    stage="commit",
    doc_type="purchase_return",
    amount=_return_value,
    title=_return_title,
)
def return_goods(ctx: Ctx, inp: S.ReturnGoods) -> dict[str, Any]:
    """Send goods from a receipt back to the supplier; raises debit notes for what was already billed."""
    ps.require_enabled(ctx)
    ps.ensure_accounts(ctx)
    from ..inv import quality
    from ..inv import service as stock
    from ..inv.models import StockEntry, Warehouse

    grn = _get(ctx, GoodsReceipt, inp.receipt_id, "goods receipt", lock=True)
    po = _get(ctx, PurchaseOrder, grn.po_id, "purchase order", lock=True)
    s = ps.supplier(ctx, grn.supplier_id)
    # An order that closed because it was fully billed opens again for the goods sent back.
    auto_closed = po.status == "closed" and all(ln.billed_qty - ln.returned_qty >= ln.qty for ln in po.lines)
    on = inp.date or ctx.today
    if on > ctx.today or on < grn.date:
        raise InvalidInput("the return date must be between the receipt date and today")
    entry = ctx.session.get(StockEntry, grn.stock_entry_id)
    assert entry is not None and entry.to_warehouse_id is not None
    wh = ctx.session.get(Warehouse, entry.to_warehouse_id)
    assert wh is not None
    by_id = {ln.id: ln for ln in grn.lines}
    picked: list[tuple[GoodsReceiptLine, Decimal]] = []
    for i, r in enumerate(inp.lines, start=1):
        gline = by_id.get(r.receipt_line_id)
        if gline is None:
            raise InvalidInput(f"line {i}: that line is not on {grn.number}")
        if any(g is gline for g, _ in picked):
            raise InvalidInput(f"line {i}: that receipt line appears twice; combine the lines")
        room = gline.qty - gline.returned_qty
        if r.qty > room:
            raise InvalidInput(
                f"line {i}: {gline.qty:g} received on {grn.number}, {gline.returned_qty:g} already returned; "
                f"{r.qty:g} more cannot go back"
            )
        picked.append((gline, r.qty))
    ret = PurchaseReturn(
        id=uuid.uuid4(),
        tenant_id=ctx.tenant_id,
        number=next_number(ctx, "purchase_return", on),
        date=on,
        supplier_id=s.id,
        po_id=po.id,
        receipt_id=grn.id,
        warehouse_id=wh.id,
        reason=inp.reason,
        value=Z,
        transporter=inp.transporter,
        vehicle_no=inp.vehicle_no,
        notes=inp.notes,
        created_by=ctx.actor.key,
    )
    ctx.session.add(ret)
    ctx.session.flush()
    m = ctx.config.coa.mapping
    je_lines: list[gl.Line] = []
    per_bill: dict[uuid.UUID, list[_Part]] = {}
    bills: dict[uuid.UUID, PurchaseBill] = {}
    for n, (gline, q) in enumerate(picked, start=1):
        pl = ctx.session.execute(
            select(PurchaseOrderLine).where(PurchaseOrderLine.id == gline.po_line_id).with_for_update()
        ).scalar_one()
        it = ctx.session.get(Item, gline.item_id)
        assert it is not None
        if not _stocked(ctx, it):
            raise InvalidState(f"{it.sku} is not a stocked item")
        rl = PurchaseReturnLine(
            id=uuid.uuid4(),
            tenant_id=ctx.tenant_id,
            return_id=ret.id,
            line_no=n,
            receipt_line_id=gline.id,
            po_line_id=pl.id,
            item_id=it.id,
            qty=q,
        )
        ctx.session.add(rl)
        ctx.session.flush()
        batch_id = None
        if gline.batch_no:
            bt = stock.batch(ctx, it, gline.batch_no)
            batch_id = bt.id if bt else None
        src = stock.Source("purchase_return", ret.id, rl.id)
        moves = []
        lot = quality.open_lot_for(ctx, grn.stock_entry_id, it.id)
        if lot is not None and lot.status == "open":
            raise InvalidState(f"{it.sku} from {grn.number} is waiting on inspection {lot.number}; decide it first")
        from_rejected = min(q, quality.rejected_left(lot)) if lot is not None else Z
        if from_rejected > 0 and lot is not None:  # rejected goods go back first, from that receipt
            moves += stock.issue(
                ctx,
                on=on,
                item=it,
                wh=wh,
                qty=from_rejected,
                src=src,
                batch_id=batch_id,
                allow_expired=True,
                types=("blocked",),
                from_move=lot.move_id,
            )
            lot.returned_qty += from_rejected
        if q > from_rejected:
            moves += stock.issue(ctx, on=on, item=it, wh=wh, qty=q - from_rejected, src=src, batch_id=batch_id)
        cost = -sum((mv.value for mv in moves), Z)
        rl.cost = cost
        ret.value += cost
        unbilled = min(q, max(pl.received_qty - pl.billed_qty, Z))
        billed = q - unbilled
        cost_unbilled = cost if billed == 0 else ps.money(cost * unbilled / q)
        cost_billed = cost - cost_unbilled
        rl.unbilled_qty = unbilled
        if unbilled > 0:
            waiting = pl.received_qty - pl.billed_qty
            grni = max(pl.received_value - pl.billed_value, Z) if unbilled >= waiting else ps.money(unbilled * pl.rate)
            je_lines += [gl.Line(m["grni"], debit=grni), gl.Line(m["inventory"], credit=cost_unbilled)]
            _variance(je_lines, m["price_variance"], grni - cost_unbilled)
            pl.received_qty -= unbilled
            pl.received_value -= grni
        if billed > 0:
            pl.returned_qty += billed
            rows = ctx.session.execute(
                select(PurchaseBillLine, PurchaseBill)
                .join(PurchaseBill, PurchaseBill.id == PurchaseBillLine.bill_id)
                .where(
                    PurchaseBillLine.po_line_id == pl.id,
                    PurchaseBill.status.in_(BOOKED),
                    PurchaseBillLine.qty > PurchaseBillLine.debited_qty,
                )
                .order_by(PurchaseBill.date, PurchaseBill.number)
                .with_for_update(of=PurchaseBillLine)
            ).all()
            left, cost_left = billed, cost_billed
            for bl, bill in rows:
                if left == 0:
                    break
                t = min(left, bl.qty - bl.debited_qty)
                c = cost_left if t == left else ps.money(cost_billed * t / billed)
                taxable = _left(bl) if t == bl.qty - bl.debited_qty else ps.money(t * bl.taxable / bl.qty)
                taxable = min(taxable, _left(bl))
                per_bill.setdefault(bill.id, []).append(_Part(bl, t, taxable, c))
                bills[bill.id] = bill
                left -= t
                cost_left -= c
            if left > 0:
                raise InvalidState(f"{it.sku}: {left:g} billed but not found on a booked bill")
        gline.returned_qty += q
    if je_lines:
        je = gl.post(
            ctx,
            on=on,
            memo=f"Return {ret.number} to {s.name} from {grn.number}"[:500],
            lines=je_lines,
            source_type="purchase_return",
            source_id=str(ret.id),
        )
        ret.journal_entry_id = je.id
    notes = []
    for bid, parts in per_bill.items():
        bill = _get(ctx, PurchaseBill, bid, "bill", lock=True)
        notes.append(
            _note(
                ctx,
                bill,
                reason="return",
                parts=parts,
                on=on,
                supplier_note_no=inp.supplier_note_no if len(per_bill) == 1 else "",
                notes=f"Goods returned on {ret.number} ({inp.reason})",
                ret=ret,
            )
        )
    if auto_closed:
        po.status = "received"
    refresh_po(ctx, po)
    ctx.session.flush()
    return {
        "id": str(ret.id),
        "number": ret.number,
        "value": str(ret.value),
        "order": po.number,
        "order_status": po.status,
        "debit_notes": [_note_result(n) for n in notes],
    }


# ------------------------------------------------------------------ clearing


def _open_bills(ctx: Ctx, sid: uuid.UUID) -> list[PurchaseBill]:
    return list(
        ctx.session.execute(
            select(PurchaseBill)
            .where(PurchaseBill.supplier_id == sid, PurchaseBill.status.in_(ps.OPEN_BILL))
            .order_by(PurchaseBill.due_date, PurchaseBill.number)
            .with_for_update()
        ).scalars()
    )


def _plan(
    bills: list[PurchaseBill], available: Decimal, allocations: list[S.PayAllocationIn] | None
) -> list[tuple[PurchaseBill, Decimal]]:
    by_id = {b.id: b for b in bills}
    plan: list[tuple[PurchaseBill, Decimal]] = []
    if allocations:
        if sum((a.amount for a in allocations), Z) > available:
            raise InvalidInput(f"allocations add up to more than the Rs {available:,.2f} available")
        for a in allocations:
            b = by_id.get(a.bill_id)
            if b is None:
                raise InvalidInput("allocation to a bill that is not open for this supplier")
            if a.amount > b.outstanding:
                raise InvalidInput(f"allocation of {a.amount} exceeds {b.number} outstanding {b.outstanding}")
            plan.append((b, a.amount))
    else:
        left = available
        for b in bills:
            if left <= 0:
                break
            take = min(left, b.outstanding)
            plan.append((b, take))
            left -= take
    if not plan:
        raise InvalidState("this supplier has no open bills to set it against")
    return plan


def _credit_title(ctx: Ctx, inp: S.ApplySupplierCredit) -> str:
    if inp.source == "payment":
        p = ctx.session.get(SupplierPayment, inp.source_id)
        return f"Set {p.number} against open bills" if p else "Set an advance against bills"
    n = ctx.session.get(SupplierDebitNote, inp.source_id)
    return f"Set {n.number} against open bills" if n else "Set a debit note against bills"


@command("p2p.apply_supplier_credit", stage="commit", doc_type="supplier_payment", title=_credit_title)
def apply_supplier_credit(ctx: Ctx, inp: S.ApplySupplierCredit) -> dict[str, Any]:
    """Set an advance, an unused payment or an open debit note against open bills (earliest due first)."""
    ps.require_enabled(ctx)
    on = inp.date or ctx.today
    if inp.source == "payment":
        pay = _get(ctx, SupplierPayment, inp.source_id, "payment", lock=True)
        if pay.unallocated <= 0:
            raise InvalidState(f"{pay.number} has nothing left to set against bills")
        plan = _plan(_open_bills(ctx, pay.supplier_id), pay.unallocated, inp.allocations)
        for bill, amt in plan:
            pay.allocations.append(SupplierPaymentAllocation(tenant_id=ctx.tenant_id, bill_id=bill.id, amount=amt))
            pay.unallocated -= amt
            _settle(bill, amt)
        number, left = pay.number, pay.unallocated
    else:
        note = _get(ctx, SupplierDebitNote, inp.source_id, "debit note", lock=True)
        if note.status != "open" or note.unapplied <= 0:
            raise InvalidState(f"{note.number} has nothing left to set against bills")
        if on < note.date:
            raise InvalidInput("the clearing date cannot be before the debit note")
        plan = _plan(_open_bills(ctx, note.supplier_id), note.unapplied, inp.allocations)
        for bill, amt in plan:
            note.allocations.append(
                SupplierDebitNoteAllocation(tenant_id=ctx.tenant_id, bill_id=bill.id, date=on, amount=amt)
            )
            note.unapplied -= amt
            _settle(bill, amt)
        note.status = "applied" if note.unapplied == 0 else "open"
        number, left = note.number, note.unapplied
    ctx.session.flush()
    return {
        "source": number,
        "applied": [{"bill": b.number, "amount": str(a), "bill_status": b.status} for b, a in plan],
        "left": str(left),
    }
