"""Credit notes, debit notes and clearing of customer credit.

* Credit note: draft -> open (credit left to use) -> applied, or cancelled while a draft.
  Posting reverses the sale and its output GST (Dr sales returns, Dr output GST, Cr
  receivable). Returned goods come back into stock at the cost they went out at
  (Dr inventory, Cr cost of goods sold). The credit is set against the invoice it corrects
  first; anything left stays with the customer until it is cleared or refunded.
* Debit note: a supplementary invoice (more billed on an earlier invoice). It is a
  ``SalesInvoice`` with ``doc_kind="debit_note"`` and is posted by ``o2c.submit_invoice``.
* Clearing: advances, unused receipts and open credit notes are set against open invoices.
  Both sides sit in the same receivable account for the same customer, so clearing posts
  nothing to the ledger; it only matches open items.
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select

from ...kernel.commands import command
from ...kernel.context import Ctx
from ...kernel.errors import InvalidInput, InvalidState
from ...kernel.numbering import next_number
from ..ledger import service as gl
from . import schemas as S
from .commands import UNPAID, _get, _intra, _set_totals, add_charges, ensure_accounts, split_charges
from .gst import LineTax, line_tax, money
from .models import (
    CreditNote,
    CreditNoteAllocation,
    CreditNoteLine,
    Customer,
    Delivery,
    DeliveryLine,
    Item,
    Payment,
    PaymentAllocation,
    SalesInvoice,
    SalesInvoiceLine,
)

ZERO = Decimal("0")
POSTED = ("unpaid", "partly_paid", "paid")


def note_deadline(ctx: Ctx, invoice_date: date) -> date:
    """Last day a credit note can cut output GST for an invoice (section 34 of the CGST Act).

    That is 30 November after the end of the financial year of the invoice. The annual
    return can make it earlier; that date is not known here, so this is the outer limit.
    """
    start_month = ctx.config.company.fiscal_year_start_month
    fy_start_year = invoice_date.year if invoice_date.month >= start_month else invoice_date.year - 1
    fy_end = date(fy_start_year + 1, start_month, 1) - timedelta(days=1)
    deadline = date(fy_end.year, 11, 30)
    return deadline if deadline > fy_end else date(fy_end.year + 1, 11, 30)


def _invoice_for_note(ctx: Ctx, invoice_id: uuid.UUID) -> SalesInvoice:
    inv = _get(ctx, SalesInvoice, invoice_id, "invoice", lock=True)
    if inv.status not in POSTED:
        raise InvalidState(f"invoice {inv.number} is {inv.status}; notes go against posted invoices only")
    return inv


def _credited(ctx: Ctx, invoice_id: uuid.UUID) -> dict[uuid.UUID, tuple[Decimal, Decimal]]:
    """Invoice line id -> (qty returned, taxable credited) on notes that are not cancelled."""
    out: dict[uuid.UUID, tuple[Decimal, Decimal]] = {}
    rows = ctx.session.execute(
        select(CreditNoteLine, CreditNote.reason)
        .join(CreditNote, CreditNote.id == CreditNoteLine.note_id)
        .where(CreditNote.invoice_id == invoice_id, CreditNote.status != "cancelled")
    ).all()
    for ln, reason in rows:
        q, t = out.get(ln.invoice_line_id, (ZERO, ZERO))
        out[ln.invoice_line_id] = (q + (ln.qty if reason == "return" else ZERO), t + ln.taxable)
    return out


# ------------------------------------------------------------------ credit notes


def _cn_amount(ctx: Ctx, inp: Any) -> Decimal | None:
    if isinstance(inp, S.CreditNoteRef):
        cn = ctx.session.get(CreditNote, inp.credit_note_id)
        return cn.grand_total if cn else None
    return None


def _cn_title(ctx: Ctx, inp: Any) -> str:
    if isinstance(inp, S.CreditNoteRef):
        cn = ctx.session.get(CreditNote, inp.credit_note_id)
        cust = ctx.session.get(Customer, cn.customer_id) if cn else None
        return f"Post credit note for {cust.name}" if cust else "Post credit note"
    inv = ctx.session.get(SalesInvoice, inp.invoice_id)
    return f"Credit note against {inv.number}" if inv else "New credit note"


@command("o2c.create_credit_note", stage="draft", doc_type="credit_note", title=_cn_title)
def create_credit_note(ctx: Ctx, inp: S.CreateCreditNote) -> dict[str, Any]:
    """Draft a credit note against a posted invoice: a return, a price cut, a discount or damage."""
    inv = _invoice_for_note(ctx, inp.invoice_id)
    on = inp.date or ctx.today
    if on < inv.date:
        raise InvalidInput(f"a credit note cannot be dated before invoice {inv.number}")
    deadline = note_deadline(ctx, inv.date)
    if on > deadline:
        raise InvalidState(
            f"GST lets a credit note against {inv.number} reduce output tax only until {deadline:%d %b %Y}; "
            "settle this as a financial adjustment outside GST instead"
        )
    by_id = {ln.id: ln for ln in inv.lines}
    done = _credited(ctx, inv.id)
    intra = _intra(ctx, inv.place_of_supply)
    restock = inp.reason == "return" if inp.restock is None else inp.restock
    wh_id = None
    if restock and ctx.config.inventory.enabled:
        from ..inv import service as stock

        wh_id = stock.warehouse(ctx, inp.warehouse).id
    cn = CreditNote(
        tenant_id=ctx.tenant_id,
        number=f"DRAFT-{uuid.uuid4().hex[:8].upper()}",
        date=on,
        customer_id=inv.customer_id,
        invoice_id=inv.id,
        place_of_supply=inv.place_of_supply,
        reason=inp.reason,
        restock=bool(restock),
        warehouse_id=wh_id,
        notes=inp.notes,
        created_by=ctx.actor.key,
    )
    taxes: list[LineTax] = []
    seen: set[uuid.UUID] = set()
    for i, nl in enumerate(inp.lines, start=1):
        il = by_id.get(nl.invoice_line_id)
        if il is None:
            raise InvalidInput("a credit note line points at a line that is not on this invoice")
        if il.id in seen:
            raise InvalidInput(f"invoice line {il.line_no} appears twice")
        seen.add(il.id)
        q_done, t_done = done.get(il.id, (ZERO, ZERO))
        unit = money(il.taxable / il.qty) if il.qty else ZERO
        if inp.reason == "return":
            if q_done + nl.qty > il.qty:
                raise InvalidInput(f"line {il.line_no}: {il.qty - q_done} left to return, not {nl.qty}")
            rate = nl.rate if nl.rate is not None else unit
        else:
            if nl.qty > il.qty:
                raise InvalidInput(f"line {il.line_no}: the invoice billed only {il.qty}")
            rate = nl.rate  # type: ignore[assignment]
        tax = line_tax(nl.qty, rate, ZERO, il.gst_rate, intra)
        if t_done + tax.taxable > il.taxable:
            raise InvalidInput(
                f"line {il.line_no}: credits would come to more than the {il.taxable} billed "
                f"({t_done} already credited)"
            )
        taxes.append(tax)
        cn.lines.append(
            CreditNoteLine(
                tenant_id=ctx.tenant_id,
                line_no=i,
                invoice_line_id=il.id,
                item_id=il.item_id,
                description=il.description,
                hsn=il.hsn,
                qty=nl.qty,
                rate=rate,
                gst_rate=il.gst_rate,
                taxable=tax.taxable,
                cgst=tax.cgst,
                sgst=tax.sgst,
                igst=tax.igst,
            )
        )
    _set_totals(cn, taxes, ctx.config.gst.round_grand_total)
    if cn.grand_total <= 0:
        raise InvalidInput("a credit note must be for a positive amount")
    ctx.session.add(cn)
    ctx.session.flush()
    return {"id": str(cn.id), "number": cn.number, "status": cn.status, "grand_total": str(cn.grand_total)}


def _issue_rate(ctx: Ctx, inv: SalesInvoice, il: SalesInvoiceLine) -> Decimal | None:
    """Unit cost the goods on an invoice line left stock at, from the moves that shipped them."""
    from ..inv.models import StockMove

    if inv.sales_order_id and il.so_line_id:
        dl_ids = list(
            ctx.session.execute(
                select(DeliveryLine.id)
                .join(Delivery, Delivery.id == DeliveryLine.delivery_id)
                .where(DeliveryLine.so_line_id == il.so_line_id, Delivery.status == "submitted")
            ).scalars()
        )
        cond = (StockMove.source_type == "delivery") & StockMove.source_line_id.in_(dl_ids)
    else:
        cond = (StockMove.source_type == "invoice") & (StockMove.source_line_id == il.id)
    qty, value = ctx.session.execute(
        select(func.coalesce(func.sum(StockMove.qty), 0), func.coalesce(func.sum(StockMove.value), 0)).where(
            cond, StockMove.qty < 0, StockMove.reverses_id.is_(None)
        )
    ).one()
    if not qty:
        return None
    return Decimal(value) / Decimal(qty)


def _restock(ctx: Ctx, cn: CreditNote, inv: SalesInvoice) -> Decimal:
    from ..inv import service as stock
    from ..inv.models import Warehouse

    wh = ctx.session.get(Warehouse, cn.warehouse_id) if cn.warehouse_id else stock.warehouse(ctx, None)
    assert wh is not None
    lines = {ln.id: ln for ln in inv.lines}
    total = ZERO
    for ln in cn.lines:
        it = ctx.session.get(Item, ln.item_id)
        if it is None or not it.is_stock_item:
            continue
        if it.has_batch:
            raise InvalidState(f"{it.sku} is tracked by batch; take it back with a stock entry naming the batch")
        rate = _issue_rate(ctx, inv, lines[ln.invoice_line_id])
        if rate is None:
            rate = stock.avg_cost(ctx, it, wh) or ZERO
        value = money(ln.qty * rate)
        stock.receive(
            ctx,
            on=cn.date,
            item=it,
            wh=wh,
            qty=ln.qty,
            rate=rate,
            value=value,
            src=stock.Source("credit_note", cn.id, ln.id),
        )
        ln.cost = value
        total += value
    stock.post_cost(
        ctx,
        on=cn.date,
        memo=f"Goods returned on credit note {cn.number}",
        debit="inventory",
        credit="cogs",
        amount=total,
        source_type="credit_note_cost",
        source_id=str(cn.id),
    )
    return total


def _apply_note(ctx: Ctx, cn: CreditNote, inv: SalesInvoice, amount: Decimal, on: date) -> None:
    cn.allocations.append(CreditNoteAllocation(tenant_id=ctx.tenant_id, invoice_id=inv.id, date=on, amount=amount))
    cn.unapplied -= amount
    cn.status = "applied" if cn.unapplied == 0 else "open"
    inv.outstanding -= amount
    inv.status = "paid" if inv.outstanding == 0 else "partly_paid"


def _cn_vars(ctx: Ctx, inp: S.CreditNoteRef) -> dict[str, Any]:
    cn = ctx.session.get(CreditNote, inp.credit_note_id)
    return {"grand_total": cn.grand_total if cn else ZERO, "reason": cn.reason if cn else ""}


@command(
    "o2c.submit_credit_note",
    stage="commit",
    doc_type="credit_note",
    amount=_cn_amount,
    title=_cn_title,
    rule_vars=_cn_vars,
)
def submit_credit_note(ctx: Ctx, inp: S.CreditNoteRef) -> dict[str, Any]:
    """Post a credit note: numbers it, reverses the sale and its GST, takes returned goods back."""
    cn = _get(ctx, CreditNote, inp.credit_note_id, "credit note", lock=True)
    if cn.status != "draft":
        raise InvalidState(f"credit note {cn.number} is {cn.status}, not draft")
    inv = _invoice_for_note(ctx, cn.invoice_id)
    ensure_accounts(ctx)
    cn.number = next_number(ctx, "credit_note", cn.date)
    m = ctx.config.coa.mapping
    lines = [
        gl.Line(m.get("sales_returns", m["sales"]), debit=cn.subtotal),
        gl.Line(m["cgst_out"], debit=cn.cgst),
        gl.Line(m["sgst_out"], debit=cn.sgst),
        gl.Line(m["igst_out"], debit=cn.igst),
        gl.Line(m["receivable"], credit=cn.grand_total, party_type="customer", party_id=cn.customer_id),
    ]
    if cn.round_off > 0:
        lines.append(gl.Line(m["round_off"], debit=cn.round_off))
    elif cn.round_off < 0:
        lines.append(gl.Line(m["round_off"], credit=-cn.round_off))
    je = gl.post(
        ctx,
        on=cn.date,
        memo=f"Credit note {cn.number} against {inv.number} ({cn.reason})",
        lines=lines,
        source_type="credit_note",
        source_id=str(cn.id),
    )
    cn.journal_entry_id = je.id
    cost = None
    if cn.restock and ctx.config.inventory.enabled:
        cost = _restock(ctx, cn, inv)
    cn.unapplied = cn.grand_total
    cn.status = "open"
    if inv.status in UNPAID:
        _apply_note(ctx, cn, inv, min(cn.unapplied, inv.outstanding), cn.date)
    out: dict[str, Any] = {
        "id": str(cn.id),
        "number": cn.number,
        "status": cn.status,
        "grand_total": str(cn.grand_total),
        "unapplied": str(cn.unapplied),
        "journal_entry": je.number,
    }
    if cost is not None:
        out["cost"] = str(cost)
    return out


@command("o2c.cancel_credit_note", stage="commit", effect="destructive", doc_type="credit_note")
def cancel_credit_note(ctx: Ctx, inp: S.CancelCreditNote) -> dict[str, Any]:
    """Cancel a draft credit note. A posted one is corrected with a debit note instead."""
    cn = _get(ctx, CreditNote, inp.credit_note_id, "credit note", lock=True)
    if cn.status != "draft":
        raise InvalidState(f"credit note {cn.number} is posted; raise a debit note to correct it")
    cn.status = "cancelled"
    cn.notes = (cn.notes + "\n" if cn.notes else "") + f"Cancelled: {inp.reason}"
    return {"id": str(cn.id), "number": cn.number, "status": cn.status, "grand_total": str(cn.grand_total)}


# ------------------------------------------------------------------ debit notes


@command("o2c.create_debit_note", stage="draft", doc_type="invoice")
def create_debit_note(ctx: Ctx, inp: S.CreateDebitNote) -> dict[str, Any]:
    """Draft a debit note billing more against a posted invoice (price rise, short billing, charges)."""
    orig = _invoice_for_note(ctx, inp.invoice_id)
    on = inp.date or ctx.today
    if on < orig.date:
        raise InvalidInput(f"a debit note cannot be dated before invoice {orig.number}")
    cust = _get(ctx, Customer, orig.customer_id, "customer")
    intra = _intra(ctx, orig.place_of_supply)
    by_id = {ln.id: ln for ln in orig.lines}
    dn = SalesInvoice(
        tenant_id=ctx.tenant_id,
        number=f"DRAFT-{uuid.uuid4().hex[:8].upper()}",
        date=on,
        customer_id=cust.id,
        place_of_supply=orig.place_of_supply,
        due_date=on + timedelta(days=cust.payment_terms_days),
        notes=inp.notes,
        created_by=ctx.actor.key,
        doc_kind="debit_note",
        against_invoice_id=orig.id,
        reason=inp.reason,
    )
    taxes: list[LineTax] = []
    for i, nl in enumerate(inp.lines, start=1):
        il = by_id.get(nl.invoice_line_id)
        if il is None:
            raise InvalidInput("a debit note line points at a line that is not on this invoice")
        if nl.qty > il.qty:
            raise InvalidInput(f"line {il.line_no}: the invoice billed only {il.qty}")
        assert nl.rate is not None
        tax = line_tax(nl.qty, nl.rate, ZERO, il.gst_rate, intra)
        taxes.append(tax)
        dn.lines.append(
            SalesInvoiceLine(
                tenant_id=ctx.tenant_id,
                line_no=i,
                item_id=il.item_id,
                description=il.description,
                hsn=il.hsn,
                qty=nl.qty,
                rate=nl.rate,
                discount_pct=ZERO,
                gst_rate=il.gst_rate,
                taxable=tax.taxable,
                cgst=tax.cgst,
                sgst=tax.sgst,
                igst=tax.igst,
            )
        )
    weights = [(ln.gst_rate, ln.taxable) for ln in (dn.lines or orig.lines)]
    rows = split_charges(weights, inp.charges, intra)
    add_charges(dn, rows, ctx.tenant_id)
    _set_totals(dn, taxes + [r[2] for r in rows], ctx.config.gst.round_grand_total)
    ctx.session.add(dn)
    ctx.session.flush()
    return {"id": str(dn.id), "number": dn.number, "status": dn.status, "grand_total": str(dn.grand_total)}


# ------------------------------------------------------------------ clearing


def open_credits(ctx: Ctx, customer_id: uuid.UUID) -> list[tuple[str, Any]]:
    """A customer's unused credit, oldest first: ("payment", Payment) or ("credit_note", CreditNote)."""
    pays = ctx.session.execute(
        select(Payment).where(Payment.customer_id == customer_id, Payment.unallocated > 0).with_for_update()
    ).scalars()
    notes = ctx.session.execute(
        select(CreditNote)
        .where(CreditNote.customer_id == customer_id, CreditNote.status == "open", CreditNote.unapplied > 0)
        .with_for_update()
    ).scalars()
    items: list[tuple[str, Any]] = [("payment", p) for p in pays] + [("credit_note", n) for n in notes]
    return sorted(items, key=lambda x: (x[1].date, x[1].number))


def _left(kind: str, src: Any) -> Decimal:
    return src.unallocated if kind == "payment" else src.unapplied


def _clearing_amount(ctx: Ctx, inp: S.ApplyCredit) -> Decimal | None:
    if inp.allocations:
        return sum((a.amount for a in inp.allocations), ZERO)
    return None


@command(
    "o2c.apply_credit",
    stage="commit",
    doc_type="customer",
    amount=_clearing_amount,
    title=lambda ctx, inp: "Clear customer credit against invoices",
)
def apply_credit(ctx: Ctx, inp: S.ApplyCredit) -> dict[str, Any]:
    """Set advances, unused receipts and open credit notes against a customer's open invoices."""
    cust = _get(ctx, Customer, inp.customer_id, "customer")
    sources = open_credits(ctx, cust.id)
    if inp.payment_id is not None:
        sources = [s for s in sources if s[0] == "payment" and s[1].id == inp.payment_id]
        if not sources:
            raise InvalidInput("that receipt has nothing left to apply for this customer")
    if inp.credit_note_id is not None:
        sources = [s for s in sources if s[0] == "credit_note" and s[1].id == inp.credit_note_id]
        if not sources:
            raise InvalidInput("that credit note has nothing left to apply for this customer")
    if not sources:
        raise InvalidState(f"{cust.name} has no advances or credit notes to apply")
    invs = list(
        ctx.session.execute(
            select(SalesInvoice)
            .where(SalesInvoice.customer_id == cust.id, SalesInvoice.status.in_(UNPAID))
            .order_by(SalesInvoice.due_date, SalesInvoice.number)
            .with_for_update()
        ).scalars()
    )
    if not invs:
        raise InvalidState(f"{cust.name} has no open invoices")
    by_id = {i.id: i for i in invs}
    targets: list[tuple[SalesInvoice, Decimal]] = []
    if inp.allocations:
        for a in inp.allocations:
            inv = by_id.get(a.invoice_id)
            if inv is None:
                raise InvalidInput("clearing against an invoice that is not open for this customer")
            if a.amount > inv.outstanding:
                raise InvalidInput(f"{a.amount} is more than {inv.number}'s outstanding {inv.outstanding}")
            targets.append((inv, a.amount))
        if sum((t[1] for t in targets), ZERO) > sum((_left(k, s) for k, s in sources), ZERO):
            raise InvalidInput("that is more than the credit available")
    else:
        targets = [(i, i.outstanding) for i in invs]
    on = ctx.today
    cleared: list[dict[str, Any]] = []
    si = 0
    for inv, want in targets:
        while want > 0 and si < len(sources):
            kind, src = sources[si]
            take = min(want, _left(kind, src))
            if take <= 0:
                si += 1
                continue
            if kind == "payment":
                src.allocations.append(
                    PaymentAllocation(tenant_id=ctx.tenant_id, invoice_id=inv.id, amount=take, date=on)
                )
                src.unallocated -= take
                inv.outstanding -= take
                inv.status = "paid" if inv.outstanding == 0 else "partly_paid"
            else:
                _apply_note(ctx, src, inv, take, on)
            cleared.append({"invoice": inv.number, "from": src.number, "amount": str(take)})
            want -= take
        if si >= len(sources):
            break
    if not cleared:
        raise InvalidState("nothing could be cleared")
    total = sum((Decimal(c["amount"]) for c in cleared), ZERO)
    return {"id": str(cust.id), "number": cust.code, "status": "cleared", "amount": str(total), "cleared": cleared}


__all__ = ["note_deadline", "open_credits"]
