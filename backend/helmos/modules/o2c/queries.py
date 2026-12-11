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
from .models import (
    Customer,
    Delivery,
    Item,
    Payment,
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
    return d


def list_items(ctx: Ctx, q: str | None = None) -> list[dict[str, Any]]:
    stmt = select(Item).order_by(Item.name)
    if q:
        stmt = stmt.where(or_(Item.name.ilike(f"%{q}%"), Item.sku.ilike(f"%{q}%")))
    return [item_dict(i) for i in ctx.session.execute(stmt).scalars()]


DOCS: dict[str, Any] = {"quotes": Quote, "sales_orders": SalesOrder, "invoices": SalesInvoice}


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
    out = []
    for d in ctx.session.execute(stmt).scalars():
        h = _head(d, names)
        if kind == "invoices":
            h.update(
                due_date=d.due_date,
                outstanding=d.outstanding,
                overdue_days=max((ctx.today - d.due_date).days, 0) if d.status in UNPAID else 0,
            )
        if kind == "quotes":
            h["valid_until"] = d.valid_until
        if kind == "sales_orders":
            h.update(source=d.source, customer_ref=d.customer_ref, delivery_date=d.delivery_date)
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
        h.update(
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
        h.update(
            due_date=d.due_date,
            outstanding=d.outstanding,
            sales_order_id=str(d.sales_order_id) if d.sales_order_id else None,
            last_reminder_on=d.last_reminder_on,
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
    collected = ctx.session.execute(
        select(func.coalesce(func.sum(Payment.amount), 0)).where(Payment.date >= start, Payment.date <= end)
    ).scalar_one()
    return {
        "start": start,
        "end": end,
        "invoices": n,
        "taxable": taxable,
        "gst": tax,
        "gross": gross,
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
