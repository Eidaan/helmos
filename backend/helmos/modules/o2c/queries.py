"""Read side of Order-to-Cash: lists, documents and receivables reports."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import object_session

from ...kernel.context import Ctx
from ...kernel.errors import NotFound
from ...kernel.models import OutboundMessage
from .commands import UNPAID, exposure
from .journey import order_stage, owed_by_order
from .models import (
    CreditNote,
    CreditNoteAllocation,
    Customer,
    CustomerRefund,
    Delivery,
    Item,
    Payment,
    PaymentAllocation,
    Quote,
    SalesInvoice,
    SalesOrder,
)

ZERO = Decimal("0")
BUCKETS = (("current", None, 0), ("1-30", 1, 30), ("31-60", 31, 60), ("61-90", 61, 90), ("90+", 91, None))


def customer_dict(c: Customer, with_exposure: Decimal | None = None) -> dict[str, Any]:
    d = {
        "id": str(c.id),
        "code": c.code,
        "name": c.name,
        "gstin": c.gstin,
        "state_code": c.state_code,
        "email": c.email,
        "phone": c.phone,
        "billing_address": c.billing_address,
        "credit_limit": c.credit_limit,
        "payment_terms_days": c.payment_terms_days,
        "credit_hold": c.credit_hold,
        "aliases": c.aliases,
        "extra": c.extra,
        "is_active": c.is_active,
    }
    if with_exposure is not None:
        d["exposure"] = with_exposure
    return d


def item_dict(i: Item) -> dict[str, Any]:
    return {
        "id": str(i.id),
        "sku": i.sku,
        "name": i.name,
        "hsn": i.hsn,
        "uom": i.uom,
        "rate": i.rate,
        "gst_rate": i.gst_rate,
        "extra": i.extra,
        "is_active": i.is_active,
    }


def _lines(doc: Any, extra: tuple[str, ...] = ()) -> list[dict[str, Any]]:
    out = []
    session = object_session(doc)
    ids = {ln.item_id for ln in doc.lines}
    skus = dict(session.execute(select(Item.id, Item.sku).where(Item.id.in_(ids))).all()) if session and ids else {}
    for ln in doc.lines:
        d = {
            k: getattr(ln, k)
            for k in (
                "line_no",
                "description",
                "hsn",
                "qty",
                "rate",
                "discount_pct",
                "gst_rate",
                "taxable",
                "cgst",
                "sgst",
                "igst",
            )
        }
        d["id"] = str(ln.id)
        d["item_id"] = str(ln.item_id)
        d["sku"] = skus.get(ln.item_id)
        for k in extra:
            d[k] = getattr(ln, k)
        out.append(d)
    return out


def _head(doc: Any, names: dict[uuid.UUID, str]) -> dict[str, Any]:
    return {
        "id": str(doc.id),
        "number": doc.number,
        "date": doc.date,
        "status": doc.status,
        "customer_id": str(doc.customer_id),
        "customer_name": names.get(doc.customer_id, ""),
        "place_of_supply": doc.place_of_supply,
        "subtotal": doc.subtotal,
        "cgst": doc.cgst,
        "sgst": doc.sgst,
        "igst": doc.igst,
        "round_off": doc.round_off,
        "grand_total": doc.grand_total,
        "notes": doc.notes,
        "created_by": doc.created_by,
        "created_at": doc.created_at,
    }


def _names(ctx: Ctx) -> dict[uuid.UUID, str]:
    return dict(ctx.session.execute(select(Customer.id, Customer.name)).all())


def list_customers(ctx: Ctx, q: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
    stmt = select(Customer).order_by(Customer.name).limit(limit)
    if q:
        like = f"%{q}%"
        stmt = stmt.where(or_(Customer.name.ilike(like), Customer.code.ilike(like), Customer.gstin.ilike(like)))
    return [customer_dict(c, exposure(ctx, c.id)) for c in ctx.session.execute(stmt).scalars()]


def get_customer(ctx: Ctx, cid: uuid.UUID) -> dict[str, Any]:
    c = ctx.session.get(Customer, cid)
    if c is None:
        raise NotFound("customer not found")
    d = customer_dict(c, exposure(ctx, c.id))
    d["open_invoices"] = [
        {
            "id": str(i.id),
            "number": i.number,
            "date": i.date,
            "due_date": i.due_date,
            "grand_total": i.grand_total,
            "outstanding": i.outstanding,
            "status": i.status,
        }
        for i in ctx.session.execute(
            select(SalesInvoice)
            .where(SalesInvoice.customer_id == c.id, SalesInvoice.status.in_(UNPAID))
            .order_by(SalesInvoice.due_date)
        ).scalars()
    ]
    d["open_credits"] = open_credit_rows(ctx, c.id)
    d["unapplied_credit"] = sum((x["amount"] for x in d["open_credits"]), ZERO)
    d["refunds"] = refund_rows(ctx, c.id)
    return d


def refund_rows(ctx: Ctx, customer_id: uuid.UUID) -> list[dict[str, Any]]:
    """Money paid back to a customer, newest first, with the credit each came out of."""
    refs = list(
        ctx.session.execute(
            select(CustomerRefund)
            .where(CustomerRefund.customer_id == customer_id)
            .order_by(CustomerRefund.date.desc(), CustomerRefund.number.desc())
            .limit(50)
        ).scalars()
    )
    pays = {
        p.id: p.number
        for p in ctx.session.execute(
            select(Payment).where(Payment.id.in_([r.payment_id for r in refs if r.payment_id]))
        ).scalars()
    }
    notes = {
        n.id: n.number
        for n in ctx.session.execute(
            select(CreditNote).where(CreditNote.id.in_([r.credit_note_id for r in refs if r.credit_note_id]))
        ).scalars()
    }
    jes = _je_numbers(ctx, [r.journal_entry_id for r in refs])
    return [
        {
            "id": str(r.id),
            "number": r.number,
            "date": r.date,
            "amount": r.amount,
            "mode": r.mode,
            "reference": r.reference,
            "reason": r.reason,
            "source_kind": "payment" if r.payment_id else "credit_note",
            "source": pays.get(r.payment_id) if r.payment_id else notes.get(r.credit_note_id),  # type: ignore[arg-type]
            "journal_entry_id": str(r.journal_entry_id) if r.journal_entry_id else None,
            "journal_entry": jes.get(r.journal_entry_id) if r.journal_entry_id else None,
            "created_by": r.created_by,
        }
        for r in refs
    ]


def _je_numbers(ctx: Ctx, ids: list[uuid.UUID | None]) -> dict[uuid.UUID, str]:
    from ..ledger.models import JournalEntry

    want = [i for i in ids if i]
    if not want:
        return {}
    return dict(
        ctx.session.execute(select(JournalEntry.id, JournalEntry.number).where(JournalEntry.id.in_(want))).all()
    )


def open_credit_rows(ctx: Ctx, customer_id: uuid.UUID) -> list[dict[str, Any]]:
    """Advances, unused receipts and credit notes not yet set against an invoice."""
    from .refunds import refunded_from_payment

    rows = [
        {
            "kind": "payment",
            "id": str(p.id),
            "number": p.number,
            "date": p.date,
            "amount": p.unallocated,
            # Tax the customer deducted was never received, so it cannot be paid back.
            "refundable": max(min(p.unallocated, p.amount - refunded_from_payment(ctx, p.id)), ZERO),
        }
        for p in ctx.session.execute(
            select(Payment).where(Payment.customer_id == customer_id, Payment.unallocated > 0)
        ).scalars()
    ] + [
        {
            "kind": "credit_note",
            "id": str(n.id),
            "number": n.number,
            "date": n.date,
            "amount": n.unapplied,
            "refundable": n.unapplied,
        }
        for n in ctx.session.execute(
            select(CreditNote).where(
                CreditNote.customer_id == customer_id, CreditNote.status == "open", CreditNote.unapplied > 0
            )
        ).scalars()
    ]
    return sorted(rows, key=lambda r: (r["date"], r["number"]))


def list_items(ctx: Ctx, q: str | None = None) -> list[dict[str, Any]]:
    stmt = select(Item).order_by(Item.name)
    if q:
        stmt = stmt.where(or_(Item.name.ilike(f"%{q}%"), Item.sku.ilike(f"%{q}%")))
    return [item_dict(i) for i in ctx.session.execute(stmt).scalars()]


DOCS: dict[str, Any] = {
    "quotes": Quote,
    "sales_orders": SalesOrder,
    "invoices": SalesInvoice,
    "credit_notes": CreditNote,
}


def _charges(inv: SalesInvoice) -> list[dict[str, Any]]:
    return [
        {
            "kind": c.kind,
            "description": c.description,
            "gst_rate": c.gst_rate,
            "taxable": c.taxable,
            "cgst": c.cgst,
            "sgst": c.sgst,
            "igst": c.igst,
        }
        for c in inv.charges
    ]


def _note_lines(cn: CreditNote) -> list[dict[str, Any]]:
    session = object_session(cn)
    ids = {ln.item_id for ln in cn.lines}
    skus = dict(session.execute(select(Item.id, Item.sku).where(Item.id.in_(ids))).all()) if session and ids else {}
    return [
        {
            "id": str(ln.id),
            "line_no": ln.line_no,
            "invoice_line_id": str(ln.invoice_line_id),
            "item_id": str(ln.item_id),
            "sku": skus.get(ln.item_id),
            "description": ln.description,
            "hsn": ln.hsn,
            "qty": ln.qty,
            "rate": ln.rate,
            "discount_pct": ZERO,
            "gst_rate": ln.gst_rate,
            "taxable": ln.taxable,
            "cgst": ln.cgst,
            "sgst": ln.sgst,
            "igst": ln.igst,
            "cost": ln.cost,
        }
        for ln in cn.lines
    ]


def list_docs(
    ctx: Ctx, kind: str, status: str | None = None, customer_id: uuid.UUID | None = None, limit: int = 200
) -> list[dict[str, Any]]:
    model = DOCS[kind]
    stmt = select(model).order_by(model.date.desc(), model.created_at.desc()).limit(limit)
    if status:
        stmt = stmt.where(model.status == status)
    if customer_id:
        stmt = stmt.where(model.customer_id == customer_id)
    names = _names(ctx)
    docs = list(ctx.session.execute(stmt).scalars())
    owed = owed_by_order(ctx, [d.id for d in docs]) if kind == "sales_orders" else {}
    out = []
    for d in docs:
        h = _head(d, names)
        if kind == "invoices":
            h.update(
                due_date=d.due_date,
                outstanding=d.outstanding,
                overdue_days=max((ctx.today - d.due_date).days, 0) if d.status in UNPAID else 0,
                doc_kind=d.doc_kind,
            )
        if kind == "credit_notes":
            h.update(reason=d.reason, unapplied=d.unapplied, invoice_id=str(d.invoice_id))
        if kind == "quotes":
            h["valid_until"] = d.valid_until
        if kind == "sales_orders":
            h.update(
                source=d.source,
                customer_ref=d.customer_ref,
                delivery_date=d.delivery_date,
                owed=owed.get(d.id, ZERO),
                stage=order_stage(d.status, owed.get(d.id, ZERO)),
            )
        out.append(h)
    return out


def get_doc(ctx: Ctx, kind: str, ident: uuid.UUID) -> dict[str, Any]:
    model = DOCS[kind]
    d = ctx.session.get(model, ident)
    if d is None:
        raise NotFound(f"{kind[:-1].replace('_', ' ')} not found")
    h = _head(d, _names(ctx))
    if kind == "sales_orders":
        h["lines"] = _lines(d, ("delivered_qty", "invoiced_qty"))
        owed = owed_by_order(ctx, [d.id]).get(d.id, ZERO)
        h.update(
            owed=owed,
            stage=order_stage(d.status, owed),
            source=d.source,
            customer_ref=d.customer_ref,
            delivery_date=d.delivery_date,
            quote_id=str(d.quote_id) if d.quote_id else None,
        )
        h["deliveries"] = [
            {"id": str(x.id), "number": x.number, "date": x.date, "status": x.status}
            for x in ctx.session.execute(select(Delivery).where(Delivery.sales_order_id == d.id)).scalars()
        ]
        h["invoices"] = [
            {"id": str(x.id), "number": x.number, "status": x.status, "grand_total": x.grand_total}
            for x in ctx.session.execute(select(SalesInvoice).where(SalesInvoice.sales_order_id == d.id)).scalars()
        ]
    elif kind == "invoices":
        h["lines"] = _lines(d)
        h["charges"] = _charges(d)
        orig = ctx.session.get(SalesInvoice, d.against_invoice_id) if d.against_invoice_id else None
        h.update(
            due_date=d.due_date,
            outstanding=d.outstanding,
            sales_order_id=str(d.sales_order_id) if d.sales_order_id else None,
            last_reminder_on=d.last_reminder_on,
            doc_kind=d.doc_kind,
            reason=d.reason,
            against_invoice=({"id": str(orig.id), "number": orig.number} if orig else None),
        )
        # What is left to credit on each line, for the credit note form.
        from .notes import _credited, note_deadline

        done = _credited(ctx, d.id)
        for ln in h["lines"]:
            q, t = done.get(uuid.UUID(ln["id"]), (ZERO, ZERO))
            ln["returned_qty"] = q
            ln["credited"] = t
        h["note_deadline"] = note_deadline(ctx, d.date)
        from ..gst.eway import invoice_bill  # local: gst reads sales, not the other way round

        h["eway_bill"] = invoice_bill(ctx, d.id)
        h["eway_required"] = d.doc_kind == "invoice" and d.grand_total > ctx.config.gst.eway_bill.threshold
    elif kind == "credit_notes":
        h["lines"] = _note_lines(d)
        inv = ctx.session.get(SalesInvoice, d.invoice_id)
        h.update(
            reason=d.reason,
            restock=d.restock,
            unapplied=d.unapplied,
            invoice={"id": str(inv.id), "number": inv.number} if inv else None,
            allocations=[
                {
                    "invoice_id": str(a.invoice_id),
                    "invoice_number": (x.number if (x := ctx.session.get(SalesInvoice, a.invoice_id)) else ""),
                    "date": a.date,
                    "amount": a.amount,
                }
                for a in d.allocations
            ],
        )
    else:
        h["lines"] = _lines(d)
        h["valid_until"] = d.valid_until
    return h


def list_payments(ctx: Ctx, limit: int = 200) -> list[dict[str, Any]]:
    names = _names(ctx)
    return [
        {
            "id": str(p.id),
            "number": p.number,
            "date": p.date,
            "customer_id": str(p.customer_id),
            "customer_name": names.get(p.customer_id, ""),
            "amount": p.amount,
            "unallocated": p.unallocated,
            "mode": p.mode,
            "reference": p.reference,
        }
        for p in ctx.session.execute(
            select(Payment).order_by(Payment.date.desc(), Payment.created_at.desc()).limit(limit)
        ).scalars()
    ]


def list_deliveries(ctx: Ctx, limit: int = 200) -> list[dict[str, Any]]:
    names = _names(ctx)
    so_numbers = dict(ctx.session.execute(select(SalesOrder.id, SalesOrder.number)).all())
    return [
        {
            "id": str(d.id),
            "number": d.number,
            "date": d.date,
            "status": d.status,
            "sales_order_id": str(d.sales_order_id),
            "sales_order_number": so_numbers.get(d.sales_order_id, ""),
            "customer_name": names.get(d.customer_id, ""),
            "lines": len(d.lines),
        }
        for d in ctx.session.execute(select(Delivery).order_by(Delivery.date.desc()).limit(limit)).scalars()
    ]


def _bucket(days: int) -> str:
    for name, lo, hi in BUCKETS:
        if (lo is None or days >= lo) and (hi is None or days <= hi):
            return name
    return "90+"


def ageing(ctx: Ctx, as_of: date | None = None) -> dict[str, Any]:
    """Receivables ageing by days past due, per customer."""
    as_of = as_of or ctx.today
    names = _names(ctx)
    per: dict[uuid.UUID, dict[str, Any]] = {}
    totals = {b[0]: ZERO for b in BUCKETS}
    for inv in ctx.session.execute(select(SalesInvoice).where(SalesInvoice.status.in_(UNPAID))).scalars():
        days = (as_of - inv.due_date).days
        b = _bucket(days) if days > 0 else "current"
        row = per.setdefault(
            inv.customer_id,
            {
                "customer_id": str(inv.customer_id),
                "customer_name": names.get(inv.customer_id, ""),
                **{x[0]: ZERO for x in BUCKETS},
                "total": ZERO,
            },
        )
        row[b] += inv.outstanding
        row["total"] += inv.outstanding
        totals[b] += inv.outstanding
    rows = sorted(per.values(), key=lambda r: r["total"], reverse=True)
    return {
        "as_of": as_of,
        "buckets": [b[0] for b in BUCKETS],
        "rows": rows,
        "totals": totals,
        "total": sum(totals.values(), ZERO),
    }


def sales_summary(ctx: Ctx, start: date, end: date) -> dict[str, Any]:
    q = select(
        func.count(SalesInvoice.id),
        func.coalesce(func.sum(SalesInvoice.subtotal), 0),
        func.coalesce(func.sum(SalesInvoice.cgst + SalesInvoice.sgst + SalesInvoice.igst), 0),
        func.coalesce(func.sum(SalesInvoice.grand_total), 0),
    ).where(SalesInvoice.status.notin_(("draft", "cancelled")), SalesInvoice.date >= start, SalesInvoice.date <= end)
    n, taxable, tax, gross = ctx.session.execute(q).one()
    cn_n, cn_taxable, cn_tax, cn_gross = ctx.session.execute(
        select(
            func.count(CreditNote.id),
            func.coalesce(func.sum(CreditNote.subtotal), 0),
            func.coalesce(func.sum(CreditNote.cgst + CreditNote.sgst + CreditNote.igst), 0),
            func.coalesce(func.sum(CreditNote.grand_total), 0),
        ).where(CreditNote.status.in_(("open", "applied")), CreditNote.date >= start, CreditNote.date <= end)
    ).one()
    collected = ctx.session.execute(
        select(func.coalesce(func.sum(Payment.amount), 0)).where(Payment.date >= start, Payment.date <= end)
    ).scalar_one()
    return {
        "start": start,
        "end": end,
        "invoices": n,
        "credit_notes": cn_n,
        "credited": cn_gross,
        "taxable": taxable - cn_taxable,
        "gst": tax - cn_tax,
        "gross": gross - cn_gross,
        "collected": collected,
    }


def top_overdue(ctx: Ctx, limit: int = 5) -> list[dict[str, Any]]:
    names = _names(ctx)
    rows = ctx.session.execute(
        select(SalesInvoice)
        .where(SalesInvoice.status.in_(UNPAID), SalesInvoice.due_date < ctx.today)
        .order_by(SalesInvoice.due_date)
        .limit(limit)
    ).scalars()
    return [
        {
            "id": str(i.id),
            "number": i.number,
            "customer_name": names.get(i.customer_id, ""),
            "outstanding": i.outstanding,
            "overdue_days": (ctx.today - i.due_date).days,
        }
        for i in rows
    ]


def outbox(ctx: Ctx, limit: int = 100) -> list[dict[str, Any]]:
    return [
        {
            "id": str(m.id),
            "to": m.to_address,
            "subject": m.subject,
            "body": m.body,
            "status": m.status,
            "doc_type": m.doc_type,
            "doc_id": m.doc_id,
            "created_by": m.created_by,
            "created_at": m.created_at,
        }
        for m in ctx.session.execute(
            select(OutboundMessage).order_by(OutboundMessage.created_at.desc()).limit(limit)
        ).scalars()
    ]


# ------------------------------------------------------------------ document flow


FLOW_KINDS = ("quotes", "sales_orders", "deliveries", "invoices", "credit_notes", "payments")


def _node(kind: str, doc: Any, depth: int, **extra: Any) -> dict[str, Any]:
    amount = getattr(doc, "grand_total", None)
    if amount is None:
        amount = getattr(doc, "amount", None)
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
    """Every sales document linked to one, from the quote down to receipts, as an indented list.

    Each node carries the numbers of the journal entries it posted, so a reader can go from any
    document to its accounting and back.
    """
    s = ctx.session
    asked = str(ident)
    root_so: SalesOrder | None = None
    root_inv: SalesInvoice | None = None
    if kind == "quotes":
        q = s.get(Quote, ident)
        if q is None:
            raise NotFound("quote not found")
        root_so = s.execute(select(SalesOrder).where(SalesOrder.quote_id == q.id)).scalars().first()
        if root_so is None:
            return {"nodes": [_node("quotes", q, 0)]}
    elif kind == "sales_orders":
        root_so = s.get(SalesOrder, ident)
    elif kind == "deliveries":
        dn = s.get(Delivery, ident)
        root_so = s.get(SalesOrder, dn.sales_order_id) if dn else None
    elif kind in ("invoices", "credit_notes", "payments"):
        if kind == "credit_notes":
            cn = s.get(CreditNote, ident)
            ident = cn.invoice_id if cn else ident
        if kind == "payments":
            first = s.execute(select(PaymentAllocation.invoice_id).where(PaymentAllocation.payment_id == ident)).first()
            if first is None:
                p = s.get(Payment, ident)
                if p is None:
                    raise NotFound("payment not found")
                return {"nodes": [_node("payments", p, 0)]}
            ident = first[0]
        root_inv = s.get(SalesInvoice, ident)
        if root_inv is not None and root_inv.against_invoice_id:
            root_inv = s.get(SalesInvoice, root_inv.against_invoice_id)
        if root_inv is not None and root_inv.sales_order_id:
            root_so = s.get(SalesOrder, root_inv.sales_order_id)
    if root_so is None and root_inv is None:
        raise NotFound("document not found")

    from ..ledger.models import JournalEntry

    nodes: list[dict[str, Any]] = []

    def add_invoice(inv: SalesInvoice, depth: int) -> None:
        nodes.append(_node("invoices", inv, depth, doc_kind=inv.doc_kind, outstanding=inv.outstanding))
        for cn in s.execute(
            select(CreditNote).where(CreditNote.invoice_id == inv.id).order_by(CreditNote.date)
        ).scalars():
            nodes.append(_node("credit_notes", cn, depth + 1, reason=cn.reason))
        for dn in s.execute(
            select(SalesInvoice).where(SalesInvoice.against_invoice_id == inv.id).order_by(SalesInvoice.date)
        ).scalars():
            add_invoice(dn, depth + 1)
        pays = s.execute(
            select(Payment, PaymentAllocation.amount)
            .join(PaymentAllocation, PaymentAllocation.payment_id == Payment.id)
            .where(PaymentAllocation.invoice_id == inv.id)
            .order_by(Payment.date)
        ).all()
        for p, amt in pays:
            nodes.append(_node("payments", p, depth + 1, applied=amt))
        for cn, amt in s.execute(
            select(CreditNote, CreditNoteAllocation.amount)
            .join(CreditNoteAllocation, CreditNoteAllocation.note_id == CreditNote.id)
            .where(CreditNoteAllocation.invoice_id == inv.id, CreditNote.invoice_id != inv.id)
        ).all():
            nodes.append(_node("credit_notes", cn, depth + 1, reason=cn.reason, applied=amt))

    if root_so is not None:
        depth = 0
        if root_so.quote_id:
            q = s.get(Quote, root_so.quote_id)
            if q is not None:
                nodes.append(_node("quotes", q, 0))
                depth = 1
        nodes.append(_node("sales_orders", root_so, depth))
        for dn in s.execute(
            select(Delivery).where(Delivery.sales_order_id == root_so.id).order_by(Delivery.date)
        ).scalars():
            nodes.append(_node("deliveries", dn, depth + 1))
        for inv in s.execute(
            select(SalesInvoice).where(SalesInvoice.sales_order_id == root_so.id).order_by(SalesInvoice.date)
        ).scalars():
            add_invoice(inv, depth + 1)
    else:
        assert root_inv is not None
        add_invoice(root_inv, 0)

    ids = [n["id"] for n in nodes]
    je: dict[str, list[dict[str, Any]]] = {}
    for e in s.execute(
        select(JournalEntry).where(JournalEntry.source_id.in_(ids)).order_by(JournalEntry.date, JournalEntry.number)
    ).scalars():
        je.setdefault(e.source_id or "", []).append(
            {"id": str(e.id), "number": e.number, "source_type": e.source_type, "reversal": e.reverses_id is not None}
        )
    for n in nodes:
        n["journals"] = je.get(n["id"], [])
        n["current"] = n["id"] == asked
    return {"nodes": nodes}


def list_credit_notes(ctx: Ctx, customer_id: uuid.UUID | None = None, limit: int = 200) -> list[dict[str, Any]]:
    return list_docs(ctx, "credit_notes", None, customer_id, limit)
