"""Shared GST helpers: periods, due dates, e-invoice preparation and the cancel guard."""

from __future__ import annotations

import calendar
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import select

from ...kernel.context import Ctx
from ...kernel.errors import InvalidState
from ..o2c.models import CreditNote, Customer, Item, SalesInvoice
from . import einvoice as ei
from .models import EInvoice

POSTED = ("unpaid", "partly_paid", "paid")


def period_of(on: date) -> str:
    return f"{on.year:04d}-{on.month:02d}"


def bounds(period: str) -> tuple[date, date]:
    y, m = (int(x) for x in period.split("-"))
    return date(y, m, 1), date(y, m, calendar.monthrange(y, m)[1])


def fp(period: str) -> str:
    """The portal's return period format, MMYYYY."""
    y, m = period.split("-")
    return f"{m}{y}"


def prev_period(period: str) -> str:
    start, _ = bounds(period)
    return period_of(start - timedelta(days=1))


def due_date(ctx: Ctx, kind: str, period: str) -> date:
    _, end = bounds(period)
    nxt = end + timedelta(days=1)
    day = ctx.config.gst.gstr1_due_day if kind == "gstr1" else ctx.config.gst.gstr3b_due_day
    return nxt.replace(day=day)


def einvoice_on(ctx: Ctx) -> bool:
    return ctx.config.gst.einvoice.enabled


def report_by(ctx: Ctx, inv_date: date) -> date | None:
    days = ctx.config.gst.einvoice.report_within_days
    return inv_date + timedelta(days=days) if days else None


def _charge_lines(ctx: Ctx, inv: SalesInvoice) -> list[ei.Line]:
    """Freight and packing as their own item lines, under the HSN of the main goods at that rate."""
    if not inv.charges:
        return []
    goods = list(inv.lines)
    if not goods and inv.against_invoice_id:
        orig = ctx.session.get(SalesInvoice, inv.against_invoice_id)
        goods = list(orig.lines) if orig else []
    main: dict[Any, Any] = {}
    for ln in goods:
        if ln.gst_rate not in main or ln.taxable > main[ln.gst_rate].taxable:
            main[ln.gst_rate] = ln
    out = []
    for c in inv.charges:
        hsn = main[c.gst_rate].hsn if c.gst_rate in main else ""
        out.append(
            ei.Line(
                description=c.description or c.kind.capitalize(),
                hsn=hsn,
                qty=Decimal("1"),
                uom="OTH",
                rate=c.taxable,
                taxable=c.taxable,
                gst_rate=c.gst_rate,
                igst=c.igst,
                cgst=c.cgst,
                sgst=c.sgst,
            )
        )
    return out


def build_for(ctx: Ctx, inv: SalesInvoice) -> tuple[dict[str, Any], list[str]]:
    co = ctx.config.company
    cust = ctx.session.get(Customer, inv.customer_id)
    assert cust is not None
    items = {
        i.id: i
        for i in ctx.session.execute(select(Item).where(Item.id.in_([ln.item_id for ln in inv.lines]))).scalars()
    }
    doc = ei.Doc(
        number=inv.number,
        date=inv.date,
        place_of_supply=inv.place_of_supply,
        subtotal=inv.subtotal,
        igst=inv.igst,
        cgst=inv.cgst,
        sgst=inv.sgst,
        round_off=inv.round_off,
        grand_total=inv.grand_total,
        lines=[
            ei.Line(
                description=ln.description or items[ln.item_id].name,
                hsn=ln.hsn,
                qty=ln.qty,
                uom=items[ln.item_id].uom,
                rate=ln.rate,
                taxable=ln.taxable,
                gst_rate=ln.gst_rate,
                igst=ln.igst,
                cgst=ln.cgst,
                sgst=ln.sgst,
            )
            for ln in inv.lines
        ]
        + _charge_lines(ctx, inv),
        typ="DBN" if inv.doc_kind == "debit_note" else "INV",
        ref=_ref(ctx, inv.against_invoice_id) if inv.doc_kind == "debit_note" else None,
    )
    return ei.build(
        ei.Seller(co.gstin, co.legal_name, co.address, co.state_code),
        ei.Buyer(cust.gstin, cust.name, cust.billing_address, cust.state_code),
        doc,
    )


def _ref(ctx: Ctx, invoice_id: Any) -> tuple[str, date] | None:
    orig = ctx.session.get(SalesInvoice, invoice_id) if invoice_id else None
    return (orig.number, orig.date) if orig else None


def build_for_note(ctx: Ctx, cn: CreditNote) -> tuple[dict[str, Any], list[str]]:
    """The IRP JSON for a credit note (document type CRN), naming the invoice it corrects."""
    co = ctx.config.company
    cust = ctx.session.get(Customer, cn.customer_id)
    assert cust is not None
    items = {
        i.id: i for i in ctx.session.execute(select(Item).where(Item.id.in_([ln.item_id for ln in cn.lines]))).scalars()
    }
    doc = ei.Doc(
        number=cn.number,
        date=cn.date,
        place_of_supply=cn.place_of_supply,
        subtotal=cn.subtotal,
        igst=cn.igst,
        cgst=cn.cgst,
        sgst=cn.sgst,
        round_off=cn.round_off,
        grand_total=cn.grand_total,
        lines=[
            ei.Line(
                description=ln.description or items[ln.item_id].name,
                hsn=ln.hsn,
                qty=ln.qty,
                uom=items[ln.item_id].uom,
                rate=ln.rate,
                taxable=ln.taxable,
                gst_rate=ln.gst_rate,
                igst=ln.igst,
                cgst=ln.cgst,
                sgst=ln.sgst,
            )
            for ln in cn.lines
        ],
        typ="CRN",
        ref=_ref(ctx, cn.invoice_id),
    )
    return ei.build(
        ei.Seller(co.gstin, co.legal_name, co.address, co.state_code),
        ei.Buyer(cust.gstin, cust.name, cust.billing_address, cust.state_code),
        doc,
    )


def einvoice_of_note(ctx: Ctx, credit_note_id: Any, *, lock: bool = False) -> EInvoice | None:
    q = select(EInvoice).where(EInvoice.credit_note_id == credit_note_id)
    if lock:
        q = q.with_for_update()
    return ctx.session.execute(q).scalar_one_or_none()


def einvoice_of(ctx: Ctx, invoice_id: Any, *, lock: bool = False) -> EInvoice | None:
    q = select(EInvoice).where(EInvoice.invoice_id == invoice_id)
    if lock:
        q = q.with_for_update()
    return ctx.session.execute(q).scalar_one_or_none()


def before_invoice_cancel(ctx: Ctx, inv: SalesInvoice, reason: str) -> None:
    """Called by o2c.cancel_invoice. A reported invoice needs its IRN cancelled first, and goods
    on an e-way bill need the bill cancelled first."""
    from .eway import before_invoice_cancel as eway_guard

    eway_guard(ctx, inv)
    e = einvoice_of(ctx, inv.id, lock=True)
    if e is None or e.status == "cancelled":
        return
    if e.status == "generated":
        hours = ctx.config.gst.einvoice.cancel_within_hours
        assert e.ack_at is not None
        if (ctx.now - e.ack_at).total_seconds() > hours * 3600:
            raise InvalidState(
                f"{inv.number} was reported to the IRP more than {hours} hours ago, so its IRN cannot be "
                "cancelled; issue a credit note instead"
            )
        raise InvalidState(f"{inv.number} has an IRN; cancel the e-invoice first, then the invoice")
    e.status = "cancelled"  # prepared but never reported: nothing to undo on the portal
    e.cancelled_at = ctx.now
    e.cancel_reason = f"Invoice cancelled: {reason}"
