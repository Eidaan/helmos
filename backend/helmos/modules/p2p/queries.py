"""Procure-to-Pay reads. Supplier bank accounts are only ever shown masked."""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select

from ...kernel.context import Ctx
from ...kernel.errors import NotFound
from ..o2c.models import Item
from . import service as ps
from .models import (
    GoodsReceipt,
    PurchaseBill,
    PurchaseBillLine,
    PurchaseOrder,
    PurchaseOrderLine,
    PurchaseReturn,
    Supplier,
    SupplierDebitNote,
    SupplierDebitNoteAllocation,
    SupplierPayment,
    SupplierPaymentAllocation,
    SupplierRefund,
    TdsDeposit,
)

Z = Decimal("0")
BUCKETS = (("not_due", None), ("1_30", 30), ("31_60", 60), ("61_90", 90), ("over_90", None))


def _sup(s: Supplier | None) -> dict[str, Any] | None:
    return {"id": str(s.id), "code": s.code, "name": s.name, "msme": s.msme} if s else None


def _suppliers(ctx: Ctx, ids: set[uuid.UUID]) -> dict[uuid.UUID, Supplier]:
    if not ids:
        return {}
    return {s.id: s for s in ctx.session.execute(select(Supplier).where(Supplier.id.in_(ids))).scalars()}


def supplier_row(ctx: Ctx, s: Supplier) -> dict[str, Any]:
    days = ps.bank_changed_days(ctx, s)
    return {
        "id": str(s.id),
        "code": s.code,
        "name": s.name,
        "gstin": s.gstin,
        "state_code": s.state_code,
        "pan": s.pan,
        "email": s.email,
        "phone": s.phone,
        "payment_terms_days": s.payment_terms_days,
        "msme": s.msme,
        "udyam_no": s.udyam_no,
        "tds_section": s.tds_section,
        "paid_to": ps.paid_to(s),
        "bank_changed_on": s.bank_changed_at.date() if s.bank_changed_at else None,
        "bank_changed_recently": ps.recently_changed(ctx, s),
        "bank_changed_days": days,
        "is_active": s.is_active,
    }


def list_suppliers(ctx: Ctx, *, q: str | None = None) -> list[dict[str, Any]]:
    stmt = select(Supplier).order_by(Supplier.name)
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(Supplier.name.ilike(like) | Supplier.code.ilike(like) | Supplier.gstin.ilike(like))
    rows = list(ctx.session.execute(stmt).scalars())
    owed = dict(
        ctx.session.execute(
            select(PurchaseBill.supplier_id, func.sum(PurchaseBill.outstanding))
            .where(PurchaseBill.status.in_(ps.OPEN_BILL))
            .group_by(PurchaseBill.supplier_id)
        ).all()
    )
    credit: dict[Any, Decimal] = {}
    for sid, amt in ctx.session.execute(
        select(SupplierPayment.supplier_id, func.sum(SupplierPayment.unallocated))
        .where(SupplierPayment.unallocated > 0)
        .group_by(SupplierPayment.supplier_id)
    ).all():
        credit[sid] = credit.get(sid, Z) + amt
    for sid, amt in ctx.session.execute(
        select(SupplierDebitNote.supplier_id, func.sum(SupplierDebitNote.unapplied))
        .where(SupplierDebitNote.status == "open")
        .group_by(SupplierDebitNote.supplier_id)
    ).all():
        credit[sid] = credit.get(sid, Z) + amt
    return [
        supplier_row(ctx, s) | {"outstanding": owed.get(s.id, Z), "unapplied_credit": credit.get(s.id, Z)} for s in rows
    ]


def supplier_detail(ctx: Ctx, sid: uuid.UUID) -> dict[str, Any]:
    s = ctx.session.get(Supplier, sid)
    if s is None:
        raise NotFound("supplier not found")
    out = supplier_row(ctx, s)
    out["address"] = s.address
    out["aliases"] = s.aliases
    out["bank_history"] = s.extra.get("bank_history", [])
    out["bills"] = list_bills(ctx, supplier_id=sid)[:50]
    out["orders"] = list_orders(ctx, supplier_id=sid)[:50]
    out["debit_notes"] = list_debit_notes(ctx, supplier_id=sid)[:50]
    out["returns"] = list_returns(ctx, supplier_id=sid)[:50]
    out["outstanding"] = sum((Decimal(b["outstanding"]) for b in out["bills"] if b["status"] in ps.OPEN_BILL), Z)
    credits = [
        {"kind": "payment", "id": str(p.id), "number": p.number, "date": p.date, "amount": p.unallocated}
        for p in ctx.session.execute(
            select(SupplierPayment)
            .where(SupplierPayment.supplier_id == sid, SupplierPayment.unallocated > 0)
            .order_by(SupplierPayment.date)
        ).scalars()
    ] + [
        {"kind": "debit_note", "id": str(n.id), "number": n.number, "date": n.date, "amount": n.unapplied}
        for n in ctx.session.execute(
            select(SupplierDebitNote)
            .where(SupplierDebitNote.supplier_id == sid, SupplierDebitNote.status == "open")
            .order_by(SupplierDebitNote.date)
        ).scalars()
    ]
    out["open_credits"] = credits
    out["unapplied_credit"] = sum((c["amount"] for c in credits), Z)
    out["refunds"] = refund_rows(ctx, sid)
    out["open_bills"] = [
        {
            "id": b["id"],
            "number": b["number"],
            "invoice": b["supplier_invoice_no"],
            "due_date": b["due_date"],
            "outstanding": b["outstanding"],
        }
        for b in sorted(out["bills"], key=lambda x: x["due_date"])
        if b["status"] in ps.OPEN_BILL
    ]
    return out


def refund_rows(ctx: Ctx, sid: uuid.UUID) -> list[dict[str, Any]]:
    """Money the supplier paid back, newest first, with the advance or note each came out of."""
    from ..ledger.models import JournalEntry

    refs = list(
        ctx.session.execute(
            select(SupplierRefund)
            .where(SupplierRefund.supplier_id == sid)
            .order_by(SupplierRefund.date.desc(), SupplierRefund.number.desc())
            .limit(50)
        ).scalars()
    )
    pays = dict(
        ctx.session.execute(
            select(SupplierPayment.id, SupplierPayment.number).where(
                SupplierPayment.id.in_([r.payment_id for r in refs if r.payment_id])
            )
        ).all()
    )
    notes = dict(
        ctx.session.execute(
            select(SupplierDebitNote.id, SupplierDebitNote.number).where(
                SupplierDebitNote.id.in_([r.debit_note_id for r in refs if r.debit_note_id])
            )
        ).all()
    )
    jes = dict(
        ctx.session.execute(
            select(JournalEntry.id, JournalEntry.number).where(
                JournalEntry.id.in_([r.journal_entry_id for r in refs if r.journal_entry_id])
            )
        ).all()
    )
    return [
        {
            "id": str(r.id),
            "number": r.number,
            "date": r.date,
            "amount": r.amount,
            "mode": r.mode,
            "reference": r.reference,
            "reason": r.reason,
            "source_kind": "payment" if r.payment_id else "debit_note",
            "source": pays.get(r.payment_id) if r.payment_id else notes.get(r.debit_note_id),
            "journal_entry_id": str(r.journal_entry_id) if r.journal_entry_id else None,
            "journal_entry": jes.get(r.journal_entry_id),
            "created_by": r.created_by,
        }
        for r in refs
    ]


# ------------------------------------------------------------------ orders


def _order_row(po: PurchaseOrder, sups: dict[uuid.UUID, Supplier], today: dt.date) -> dict[str, Any]:
    ordered = sum((ln.qty for ln in po.lines), Z)
    received = sum((ln.received_qty for ln in po.lines), Z)
    return {
        "id": str(po.id),
        "number": po.number,
        "date": po.date,
        "status": po.status,
        "supplier": _sup(sups.get(po.supplier_id)),
        "expected_date": po.expected_date,
        "late": po.status in ("open", "partly_received") and po.expected_date is not None and po.expected_date < today,
        "grand_total": po.grand_total,
        "received_pct": (received / ordered * 100).quantize(Decimal("1")) if ordered else Z,
        "source": po.source,
    }


def list_orders(ctx: Ctx, *, status: str | None = None, supplier_id: uuid.UUID | None = None) -> list[dict[str, Any]]:
    stmt = select(PurchaseOrder).order_by(PurchaseOrder.date.desc(), PurchaseOrder.number.desc())
    if status == "open":
        stmt = stmt.where(PurchaseOrder.status.in_(("open", "partly_received", "received")))
    elif status:
        stmt = stmt.where(PurchaseOrder.status == status)
    if supplier_id:
        stmt = stmt.where(PurchaseOrder.supplier_id == supplier_id)
    rows = list(ctx.session.execute(stmt.limit(500)).scalars())
    sups = _suppliers(ctx, {p.supplier_id for p in rows})
    return [_order_row(p, sups, ctx.today) for p in rows]


def order_detail(ctx: Ctx, po_id: uuid.UUID) -> dict[str, Any]:
    po = ctx.session.get(PurchaseOrder, po_id)
    if po is None:
        raise NotFound("purchase order not found")
    sups = _suppliers(ctx, {po.supplier_id})
    items = {
        i.id: i for i in ctx.session.execute(select(Item).where(Item.id.in_({ln.item_id for ln in po.lines}))).scalars()
    }
    out = _order_row(po, sups, ctx.today)
    out |= {
        "notes": po.notes,
        "subtotal": po.subtotal,
        "cgst": po.cgst,
        "sgst": po.sgst,
        "igst": po.igst,
        "round_off": po.round_off,
        "created_by": po.created_by,
        "lines": [
            {
                "id": str(ln.id),
                "line_no": ln.line_no,
                "sku": items[ln.item_id].sku if ln.item_id in items else None,
                "description": ln.description,
                "hsn": ln.hsn,
                "qty": ln.qty,
                "rate": ln.rate,
                "gst_rate": ln.gst_rate,
                "taxable": ln.taxable,
                "received_qty": ln.received_qty,
                "billed_qty": ln.billed_qty,
                "returned_qty": ln.returned_qty,
                "stocked": bool(
                    ctx.config.inventory.enabled and ln.item_id in items and items[ln.item_id].is_stock_item
                ),
            }
            for ln in po.lines
        ],
        "receipts": [
            {
                "id": str(g.id),
                "number": g.number,
                "date": g.date,
                "value": g.value,
                "challan": g.supplier_challan,
                "lines": [
                    {
                        "id": str(gl_.id),
                        "sku": items[gl_.item_id].sku if gl_.item_id in items else None,
                        "description": items[gl_.item_id].name if gl_.item_id in items else "",
                        "qty": gl_.qty,
                        "returned_qty": gl_.returned_qty,
                        "rate": gl_.rate,
                        "batch_no": gl_.batch_no,
                    }
                    for gl_ in g.lines
                ],
            }
            for g in ctx.session.execute(
                select(GoodsReceipt).where(GoodsReceipt.po_id == po.id).order_by(GoodsReceipt.date)
            ).scalars()
        ],
        "returns": list_returns(ctx, po_id=po.id),
        "bills": [
            {"id": str(b.id), "number": b.number, "invoice": b.supplier_invoice_no, "status": b.status}
            for b in ctx.session.execute(
                select(PurchaseBill).where(PurchaseBill.po_id == po.id).order_by(PurchaseBill.date)
            ).scalars()
        ],
    }
    return out


def received_not_billed(ctx: Ctx, *, older_than_days: int = 0) -> list[dict[str, Any]]:
    """Goods received against an order that no bill covers yet, oldest receipt first."""
    rows = ctx.session.execute(
        select(PurchaseOrderLine, PurchaseOrder)
        .join(PurchaseOrder, PurchaseOrder.id == PurchaseOrderLine.po_id)
        .where(
            PurchaseOrderLine.received_qty > PurchaseOrderLine.billed_qty,
            PurchaseOrder.status.in_(("open", "partly_received", "received", "closed")),
        )
    ).all()
    out = []
    for pl, po in rows:
        last = ctx.session.execute(
            select(func.max(GoodsReceipt.date)).where(GoodsReceipt.po_id == po.id)
        ).scalar_one_or_none()
        if last is None or (ctx.today - last).days < older_than_days:
            continue
        out.append(
            {
                "po_id": str(po.id),
                "po": po.number,
                "supplier_id": str(po.supplier_id),
                "po_line_id": str(pl.id),
                "description": pl.description,
                "qty": pl.received_qty - pl.billed_qty,
                "rate": pl.rate,
                "value": pl.received_value - pl.billed_value,
                "received_on": last,
                "days": (ctx.today - last).days,
            }
        )
    return sorted(out, key=lambda r: r["received_on"])


# ------------------------------------------------------------------ bills


def _bill_row(b: PurchaseBill, sups: dict[uuid.UUID, Supplier], today: dt.date) -> dict[str, Any]:
    s = sups.get(b.supplier_id)
    open_ = b.status in ps.OPEN_BILL
    return {
        "id": str(b.id),
        "number": b.number,
        "supplier": _sup(s),
        "supplier_invoice_no": b.supplier_invoice_no,
        "supplier_invoice_date": b.supplier_invoice_date,
        "date": b.date,
        "due_date": b.due_date,
        "overdue_days": (today - b.due_date).days if open_ and b.due_date < today else 0,
        "status": b.status,
        "grand_total": b.grand_total,
        "tds_amount": b.tds_amount,
        "payable": b.payable,
        "outstanding": b.outstanding,
        "match": b.match.get("status"),
        "exceptions": len(b.match.get("exceptions", [])),
        "reverse_charge": b.reverse_charge,
        "source": b.source,
    }


def list_bills(ctx: Ctx, *, status: str | None = None, supplier_id: uuid.UUID | None = None) -> list[dict[str, Any]]:
    stmt = select(PurchaseBill).order_by(PurchaseBill.date.desc(), PurchaseBill.number.desc())
    if status == "open":
        stmt = stmt.where(PurchaseBill.status.in_(ps.OPEN_BILL))
    elif status:
        stmt = stmt.where(PurchaseBill.status == status)
    if supplier_id:
        stmt = stmt.where(PurchaseBill.supplier_id == supplier_id)
    rows = list(ctx.session.execute(stmt.limit(500)).scalars())
    sups = _suppliers(ctx, {b.supplier_id for b in rows})
    return [_bill_row(b, sups, ctx.today) for b in rows]


def bill_detail(ctx: Ctx, bill_id: uuid.UUID) -> dict[str, Any]:
    b = ctx.session.get(PurchaseBill, bill_id)
    if b is None:
        raise NotFound("bill not found")
    sups = _suppliers(ctx, {b.supplier_id})
    po = ctx.session.get(PurchaseOrder, b.po_id) if b.po_id else None
    out = _bill_row(b, sups, ctx.today)
    out |= {
        "order": {"id": str(po.id), "number": po.number} if po else None,
        "subtotal": b.subtotal,
        "cgst": b.cgst,
        "sgst": b.sgst,
        "igst": b.igst,
        "round_off": b.round_off,
        "itc_eligible": b.itc_eligible,
        "tds": {"section": b.tds_section, "rate": b.tds_rate, "base": b.tds_base, "note": b.tds_note}
        if b.tds_section
        else None,
        "tds_paid": b.tds_deposit_id is not None,
        "match_detail": b.match,
        "msme_deadline": b.due_date if sups.get(b.supplier_id) and sups[b.supplier_id].msme else None,
        "notes": b.notes,
        "created_by": b.created_by,
        "debit_notes": list_debit_notes(ctx, bill_id=b.id),
        "applied": [
            {"kind": "payment", "id": str(p.id), "number": p.number, "date": p.date, "amount": a}
            for p, a in ctx.session.execute(
                select(SupplierPayment, SupplierPaymentAllocation.amount)
                .join(SupplierPaymentAllocation, SupplierPaymentAllocation.payment_id == SupplierPayment.id)
                .where(SupplierPaymentAllocation.bill_id == b.id)
                .order_by(SupplierPayment.date)
            ).all()
        ]
        + [
            {"kind": "debit_note", "id": str(n.id), "number": n.number, "date": d, "amount": a}
            for n, a, d in ctx.session.execute(
                select(SupplierDebitNote, SupplierDebitNoteAllocation.amount, SupplierDebitNoteAllocation.date)
                .join(SupplierDebitNoteAllocation, SupplierDebitNoteAllocation.note_id == SupplierDebitNote.id)
                .where(SupplierDebitNoteAllocation.bill_id == b.id)
                .order_by(SupplierDebitNoteAllocation.date)
            ).all()
        ],
        "lines": [
            {
                "id": str(ln.id),
                "line_no": ln.line_no,
                "description": ln.description,
                "account": ln.account_code,
                "cost_centre": ln.cost_centre,
                "on_order": ln.po_line_id is not None,
                "debited_qty": ln.debited_qty,
                "debited_value": ln.debited_value,
                "left_to_reduce": ln.taxable - ln.debited_value,
                "landed": ln.landed or None,
                "hsn": ln.hsn,
                "qty": ln.qty,
                "rate": ln.rate,
                "gst_rate": ln.gst_rate,
                "taxable": ln.taxable,
                "tax": ln.cgst + ln.sgst + ln.igst,
            }
            for ln in b.lines
        ],
    }
    return out


# ------------------------------------------------------------------ payables


def _bucket(days: int) -> str:
    if days <= 0:
        return "not_due"
    if days <= 30:
        return "1_30"
    if days <= 60:
        return "31_60"
    if days <= 90:
        return "61_90"
    return "over_90"


def payables(ctx: Ctx, *, within_days: int = 7) -> dict[str, Any]:
    """What is owed to suppliers, by how late it is, and what falls due soon."""
    rows = list(
        ctx.session.execute(
            select(PurchaseBill)
            .where(PurchaseBill.status.in_(ps.OPEN_BILL))
            .order_by(PurchaseBill.due_date, PurchaseBill.number)
        ).scalars()
    )
    sups = _suppliers(ctx, {b.supplier_id for b in rows})
    totals = {k: Z for k, _ in BUCKETS}
    by_supplier: dict[uuid.UUID, dict[str, Any]] = {}
    soon = ctx.today + dt.timedelta(days=within_days)
    due_soon, msme_at_risk = [], []
    for b in rows:
        late = (ctx.today - b.due_date).days
        k = _bucket(late)
        totals[k] += b.outstanding
        s = sups[b.supplier_id]
        row = by_supplier.setdefault(
            s.id, {"supplier": _sup(s), "outstanding": Z, "overdue": Z, "bills": 0, **{b2: Z for b2, _ in BUCKETS}}
        )
        row["outstanding"] += b.outstanding
        row[k] += b.outstanding
        row["bills"] += 1
        if late > 0:
            row["overdue"] += b.outstanding
        if b.due_date <= soon:
            due_soon.append(_bill_row(b, sups, ctx.today))
        if s.msme and (b.due_date - ctx.today).days <= within_days:
            msme_at_risk.append(_bill_row(b, sups, ctx.today) | {"days_left": (b.due_date - ctx.today).days})
    return {
        "as_of": ctx.today,
        "total": sum(totals.values(), Z),
        "buckets": totals,
        "suppliers": sorted(by_supplier.values(), key=lambda r: -r["outstanding"]),
        "due_soon": due_soon,
        "msme_at_risk": msme_at_risk,
        "received_not_billed": received_not_billed(ctx),
    }


def list_payments(ctx: Ctx, *, supplier_id: uuid.UUID | None = None) -> list[dict[str, Any]]:
    stmt = select(SupplierPayment).order_by(SupplierPayment.date.desc(), SupplierPayment.number.desc())
    if supplier_id:
        stmt = stmt.where(SupplierPayment.supplier_id == supplier_id)
    rows = list(ctx.session.execute(stmt.limit(500)).scalars())
    sups = _suppliers(ctx, {p.supplier_id for p in rows})
    return [
        {
            "id": str(p.id),
            "number": p.number,
            "date": p.date,
            "supplier": _sup(sups.get(p.supplier_id)),
            "amount": p.amount,
            "unallocated": p.unallocated,
            "mode": p.mode,
            "reference": p.reference,
            "paid_to": p.paid_to,
            "bills": len(p.allocations),
        }
        for p in rows
    ]


# ------------------------------------------------------------------ TDS


def tds(ctx: Ctx) -> dict[str, Any]:
    """TDS deducted from suppliers by month, what is still to be paid, and when it is due."""
    bills = list(
        ctx.session.execute(
            select(PurchaseBill).where(
                PurchaseBill.tds_amount > 0, PurchaseBill.status.in_(("unpaid", "partly_paid", "paid"))
            )
        ).scalars()
    )
    months: dict[str, dict[str, Any]] = {}
    for b in bills:
        period = b.date.strftime("%Y-%m")
        m = months.setdefault(period, {"period": period, "deducted": Z, "unpaid": Z, "bills": 0, "by_section": {}})
        m["deducted"] += b.tds_amount
        m["bills"] += 1
        assert b.tds_section is not None
        m["by_section"][b.tds_section] = m["by_section"].get(b.tds_section, Z) + b.tds_amount
        if b.tds_deposit_id is None:
            m["unpaid"] += b.tds_amount
    for m in months.values():
        due = ps.tds_due(ctx, m["period"])
        m["due"] = due
        m["late"] = m["unpaid"] > 0 and due < ctx.today
    deposits = [
        {
            "id": str(d.id),
            "number": d.number,
            "period": d.period,
            "date": d.date,
            "amount": d.amount,
            "challan": d.challan,
            "by_section": d.by_section,
            "late": d.date > ps.tds_due(ctx, d.period),
        }
        for d in ctx.session.execute(select(TdsDeposit).order_by(TdsDeposit.date.desc())).scalars()
    ]
    return {
        "months": sorted(months.values(), key=lambda m: m["period"], reverse=True),
        "deposits": deposits,
        "sections": {
            k: {"label": v.label, "rate": v.rate, "enabled": v.enabled} for k, v in ctx.config.purchasing.tds.items()
        },
    }


# ------------------------------------------------------------------ receipts, returns and debit notes


def list_receipts(ctx: Ctx, *, supplier_id: uuid.UUID | None = None, q: str | None = None) -> list[dict[str, Any]]:
    """Goods receipts, newest first: a freight or clearing bill picks the receipt it adds cost to."""
    stmt = select(GoodsReceipt).order_by(GoodsReceipt.date.desc(), GoodsReceipt.number.desc())
    if supplier_id:
        stmt = stmt.where(GoodsReceipt.supplier_id == supplier_id)
    if q:
        stmt = stmt.where(GoodsReceipt.number.ilike(f"%{q.strip()}%"))
    rows = list(ctx.session.execute(stmt.limit(300)).scalars())
    sups = _suppliers(ctx, {g.supplier_id for g in rows})
    pos = {
        p.id: p.number
        for p in ctx.session.execute(
            select(PurchaseOrder).where(PurchaseOrder.id.in_({g.po_id for g in rows}))
        ).scalars()
    }
    return [
        {
            "id": str(g.id),
            "number": g.number,
            "date": g.date,
            "supplier": _sup(sups.get(g.supplier_id)),
            "order": pos.get(g.po_id),
            "po_id": str(g.po_id),
            "value": g.value,
            "challan": g.supplier_challan,
        }
        for g in rows
    ]


def _return_row(r: PurchaseReturn, sups: dict[uuid.UUID, Supplier]) -> dict[str, Any]:
    return {
        "id": str(r.id),
        "number": r.number,
        "date": r.date,
        "status": r.status,
        "supplier": _sup(sups.get(r.supplier_id)),
        "reason": r.reason,
        "value": r.value,
        "qty": sum((ln.qty for ln in r.lines), Z),
    }


def list_returns(
    ctx: Ctx, *, supplier_id: uuid.UUID | None = None, po_id: uuid.UUID | None = None
) -> list[dict[str, Any]]:
    stmt = select(PurchaseReturn).order_by(PurchaseReturn.date.desc(), PurchaseReturn.number.desc())
    if supplier_id:
        stmt = stmt.where(PurchaseReturn.supplier_id == supplier_id)
    if po_id:
        stmt = stmt.where(PurchaseReturn.po_id == po_id)
    rows = list(ctx.session.execute(stmt.limit(500)).scalars())
    sups = _suppliers(ctx, {r.supplier_id for r in rows})
    return [_return_row(r, sups) for r in rows]


def return_detail(ctx: Ctx, rid: uuid.UUID) -> dict[str, Any]:
    r = ctx.session.get(PurchaseReturn, rid)
    if r is None:
        raise NotFound("purchase return not found")
    sups = _suppliers(ctx, {r.supplier_id})
    items = {
        i.id: i for i in ctx.session.execute(select(Item).where(Item.id.in_({ln.item_id for ln in r.lines}))).scalars()
    }
    grn = ctx.session.get(GoodsReceipt, r.receipt_id)
    po = ctx.session.get(PurchaseOrder, r.po_id) if r.po_id else None
    return _return_row(r, sups) | {
        "receipt": {"id": str(grn.id), "number": grn.number} if grn else None,
        "order": {"id": str(po.id), "number": po.number} if po else None,
        "transporter": r.transporter,
        "vehicle_no": r.vehicle_no,
        "notes": r.notes,
        "created_by": r.created_by,
        "lines": [
            {
                "line_no": ln.line_no,
                "sku": items[ln.item_id].sku if ln.item_id in items else None,
                "description": items[ln.item_id].name if ln.item_id in items else "",
                "qty": ln.qty,
                "unbilled_qty": ln.unbilled_qty,
                "billed_qty": ln.qty - ln.unbilled_qty,
                "cost": ln.cost,
            }
            for ln in r.lines
        ],
        "debit_notes": list_debit_notes(ctx, return_id=r.id),
    }


def _note_row(
    n: SupplierDebitNote, sups: dict[uuid.UUID, Supplier], bills: dict[uuid.UUID, PurchaseBill]
) -> dict[str, Any]:
    b = bills.get(n.bill_id)
    return {
        "id": str(n.id),
        "number": n.number,
        "date": n.date,
        "status": n.status,
        "supplier": _sup(sups.get(n.supplier_id)),
        "bill": {"id": str(b.id), "number": b.number, "invoice": b.supplier_invoice_no} if b else None,
        "reason": n.reason,
        "supplier_note_no": n.supplier_note_no,
        "subtotal": n.subtotal,
        "tax": n.cgst + n.sgst + n.igst,
        "amount": n.amount,
        "unapplied": n.unapplied,
    }


def list_debit_notes(
    ctx: Ctx,
    *,
    supplier_id: uuid.UUID | None = None,
    bill_id: uuid.UUID | None = None,
    return_id: uuid.UUID | None = None,
    status: str | None = None,
) -> list[dict[str, Any]]:
    stmt = select(SupplierDebitNote).order_by(SupplierDebitNote.date.desc(), SupplierDebitNote.number.desc())
    if supplier_id:
        stmt = stmt.where(SupplierDebitNote.supplier_id == supplier_id)
    if bill_id:
        stmt = stmt.where(SupplierDebitNote.bill_id == bill_id)
    if return_id:
        stmt = stmt.where(SupplierDebitNote.return_id == return_id)
    if status:
        stmt = stmt.where(SupplierDebitNote.status == status)
    rows = list(ctx.session.execute(stmt.limit(500)).scalars())
    sups = _suppliers(ctx, {n.supplier_id for n in rows})
    bills = {
        b.id: b
        for b in ctx.session.execute(
            select(PurchaseBill).where(PurchaseBill.id.in_({n.bill_id for n in rows}))
        ).scalars()
    }
    return [_note_row(n, sups, bills) for n in rows]


def debit_note_detail(ctx: Ctx, nid: uuid.UUID) -> dict[str, Any]:
    n = ctx.session.get(SupplierDebitNote, nid)
    if n is None:
        raise NotFound("debit note not found")
    sups = _suppliers(ctx, {n.supplier_id})
    b = ctx.session.get(PurchaseBill, n.bill_id)
    ret = ctx.session.get(PurchaseReturn, n.return_id) if n.return_id else None
    alloc_bills = {
        x.id: x
        for x in ctx.session.execute(
            select(PurchaseBill).where(PurchaseBill.id.in_({a.bill_id for a in n.allocations}))
        ).scalars()
    }
    return _note_row(n, sups, {b.id: b} if b else {}) | {
        "cgst": n.cgst,
        "sgst": n.sgst,
        "igst": n.igst,
        "reverse_charge": b.reverse_charge if b else False,
        "return": {"id": str(ret.id), "number": ret.number} if ret else None,
        "in_purchase_register": n.inward_id is not None,
        "notes": n.notes,
        "created_by": n.created_by,
        "lines": [
            {
                "line_no": ln.line_no,
                "description": ln.description,
                "hsn": ln.hsn,
                "qty": ln.qty,
                "rate": ln.rate,
                "gst_rate": ln.gst_rate,
                "taxable": ln.taxable,
                "tax": ln.cgst + ln.sgst + ln.igst,
                "cost": ln.cost,
            }
            for ln in n.lines
        ],
        "allocations": [
            {
                "bill": {"id": str(a.bill_id), "number": alloc_bills[a.bill_id].number}
                if a.bill_id in alloc_bills
                else None,
                "date": a.date,
                "amount": a.amount,
            }
            for a in n.allocations
        ],
    }


# ------------------------------------------------------------------ document flow


FLOW_KINDS = (
    "purchase_orders",
    "goods_receipts",
    "purchase_returns",
    "purchase_bills",
    "supplier_debit_notes",
    "supplier_payments",
)


def _node(kind: str, doc: Any, depth: int, amount: Decimal | None = None, **extra: Any) -> dict[str, Any]:
    return {
        "kind": kind,
        "id": str(doc.id),
        "number": doc.number,
        "date": doc.date,
        "status": getattr(doc, "status", "posted"),
        "amount": amount,
        "depth": depth,
        **extra,
    }


def document_flow(ctx: Ctx, kind: str, ident: uuid.UUID) -> dict[str, Any]:
    """Every purchase document linked to one, order to payment, as an indented list, each with
    the journal entries it posted."""
    from ..ledger.models import JournalEntry

    s = ctx.session
    asked = str(ident)
    po: PurchaseOrder | None = None
    bill: PurchaseBill | None = None
    if kind == "purchase_orders":
        po = s.get(PurchaseOrder, ident)
    elif kind == "goods_receipts":
        g = s.get(GoodsReceipt, ident)
        po = s.get(PurchaseOrder, g.po_id) if g else None
    elif kind == "purchase_returns":
        r = s.get(PurchaseReturn, ident)
        po = s.get(PurchaseOrder, r.po_id) if r and r.po_id else None
    elif kind in ("purchase_bills", "supplier_debit_notes", "supplier_payments"):
        bid: uuid.UUID | None = ident
        if kind == "supplier_debit_notes":
            n = s.get(SupplierDebitNote, ident)
            bid = n.bill_id if n else None
        elif kind == "supplier_payments":
            row = s.execute(
                select(SupplierPaymentAllocation.bill_id).where(SupplierPaymentAllocation.payment_id == ident)
            ).first()
            if row is None:
                p = s.get(SupplierPayment, ident)
                if p is None:
                    raise NotFound("payment not found")
                return {"nodes": [_node("supplier_payments", p, 0, p.amount, current=True, journals=[])]}
            bid = row[0]
        bill = s.get(PurchaseBill, bid) if bid else None
        if bill is not None and bill.po_id:
            po = s.get(PurchaseOrder, bill.po_id)
    if po is None and bill is None:
        raise NotFound("document not found")

    nodes: list[dict[str, Any]] = []
    seen: set[str] = set()

    def add(n: dict[str, Any]) -> None:
        nodes.append(n)
        seen.add(n["id"])

    def add_bill(b: PurchaseBill, depth: int, **extra: Any) -> None:
        add(_node("purchase_bills", b, depth, b.grand_total, outstanding=b.outstanding, **extra))
        for n in s.execute(
            select(SupplierDebitNote).where(SupplierDebitNote.bill_id == b.id).order_by(SupplierDebitNote.date)
        ).scalars():
            add(_node("supplier_debit_notes", n, depth + 1, n.amount, reason=n.reason))
        for p, amt in s.execute(
            select(SupplierPayment, SupplierPaymentAllocation.amount)
            .join(SupplierPaymentAllocation, SupplierPaymentAllocation.payment_id == SupplierPayment.id)
            .where(SupplierPaymentAllocation.bill_id == b.id)
            .order_by(SupplierPayment.date)
        ).all():
            add(_node("supplier_payments", p, depth + 1, p.amount, applied=amt))
        for n, amt in s.execute(
            select(SupplierDebitNote, SupplierDebitNoteAllocation.amount)
            .join(SupplierDebitNoteAllocation, SupplierDebitNoteAllocation.note_id == SupplierDebitNote.id)
            .where(SupplierDebitNoteAllocation.bill_id == b.id, SupplierDebitNote.bill_id != b.id)
        ).all():
            add(_node("supplier_debit_notes", n, depth + 1, n.amount, reason=n.reason, applied=amt))

    if po is not None:
        add(_node("purchase_orders", po, 0, po.grand_total))
        for g in s.execute(
            select(GoodsReceipt).where(GoodsReceipt.po_id == po.id).order_by(GoodsReceipt.date)
        ).scalars():
            add(_node("goods_receipts", g, 1, g.value, entry_id=str(g.stock_entry_id)))
            for r in s.execute(
                select(PurchaseReturn).where(PurchaseReturn.receipt_id == g.id).order_by(PurchaseReturn.date)
            ).scalars():
                add(_node("purchase_returns", r, 2, r.value, reason=r.reason))
            landed = s.execute(
                select(PurchaseBill)
                .join(PurchaseBillLine, PurchaseBillLine.bill_id == PurchaseBill.id)
                .where(PurchaseBillLine.receipt_id == g.id)
                .distinct()
            ).scalars()
            for b in landed:
                add(_node("purchase_bills", b, 2, b.grand_total, outstanding=b.outstanding, landed_cost=True))
        line_ids = [ln.id for ln in po.lines]
        bills = s.execute(
            select(PurchaseBill)
            .where(
                (PurchaseBill.po_id == po.id)
                | PurchaseBill.id.in_(select(PurchaseBillLine.bill_id).where(PurchaseBillLine.po_line_id.in_(line_ids)))
            )
            .order_by(PurchaseBill.date, PurchaseBill.number)
        ).scalars()
        for b in bills:
            if str(b.id) not in seen:
                add_bill(b, 1)
    else:
        assert bill is not None
        add_bill(bill, 0)

    ids = [n["id"] for n in nodes] + [n["entry_id"] for n in nodes if n.get("entry_id")]
    je: dict[str, list[dict[str, Any]]] = {}
    for e in s.execute(
        select(JournalEntry).where(JournalEntry.source_id.in_(ids)).order_by(JournalEntry.date, JournalEntry.number)
    ).scalars():
        je.setdefault(e.source_id or "", []).append(
            {"id": str(e.id), "number": e.number, "source_type": e.source_type, "reversal": e.reverses_id is not None}
        )
    for n in nodes:
        n["journals"] = je.get(n["id"], []) + je.get(n.pop("entry_id", None) or "", [])
        n["current"] = n["id"] == asked
    return {"nodes": nodes}
