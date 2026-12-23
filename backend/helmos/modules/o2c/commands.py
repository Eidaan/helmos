"""Order-to-Cash commands.

Document lifecycle (corrections are reversals, never edits of posted data):

* Quote: draft -> sent -> accepted | rejected
* Sales order: draft -> open -> partly_delivered -> delivered -> completed, or cancelled
* Delivery: draft -> submitted
* Sales invoice: draft -> unpaid -> partly_paid -> paid, or cancelled (with a reversal entry)
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import jsonschema
from sqlalchemy import func, select

from ...kernel.commands import command
from ...kernel.context import Ctx
from ...kernel.errors import InvalidInput, InvalidState, NotFound
from ...kernel.models import OutboundMessage
from ...kernel.money import inr
from ...kernel.numbering import next_number
from ..ledger import service as gl
from . import schemas as S
from .gst import LineTax, line_tax, money, totals
from .models import (
    CreditNote,
    Customer,
    Delivery,
    DeliveryLine,
    Item,
    Payment,
    PaymentAllocation,
    Quote,
    QuoteLine,
    SalesInvoice,
    SalesInvoiceCharge,
    SalesInvoiceLine,
    SalesOrder,
    SalesOrderLine,
)

ZERO = Decimal("0")
OPEN_SO = ("open", "partly_delivered", "delivered")
UNPAID = ("unpaid", "partly_paid")


# ------------------------------------------------------------------ helpers


def _get[T](ctx: Ctx, model: type[T], ident: uuid.UUID, label: str, *, lock: bool = False) -> T:
    q = select(model).where(model.id == ident)  # type: ignore[attr-defined]
    if lock:
        q = q.with_for_update()
    obj = ctx.session.execute(q).scalar_one_or_none()
    if obj is None:
        raise NotFound(f"{label} not found")
    return obj


def _validate_extra(ctx: Ctx, doc: str, extra: dict[str, Any]) -> dict[str, Any]:
    schema = ctx.config.fields.get(doc)
    if schema:
        try:
            jsonschema.validate(extra, schema)
        except jsonschema.ValidationError as exc:
            raise InvalidInput(f"custom field error on {doc}: {exc.message}") from exc
    elif extra:
        raise InvalidInput(f"{doc} has no custom fields configured")
    return extra


def _check_gst_rate(ctx: Ctx, rate: Decimal) -> None:
    allowed = {Decimal(r) for r in ctx.config.gst.rates}
    if rate not in allowed:
        raise InvalidInput(f"GST rate {rate}% is not one of the configured slabs {sorted(allowed)}")


def _resolve_item(ctx: Ctx, line: S.LineIn) -> Item:
    if line.item_id is not None:
        item = ctx.session.get(Item, line.item_id)
    else:
        item = ctx.session.execute(
            select(Item).where(func.lower(Item.sku) == (line.sku or "").lower())
        ).scalar_one_or_none()
    if item is None or not item.is_active:
        raise InvalidInput(f"item {line.item_id or line.sku} not found or inactive")
    return item


def _intra(ctx: Ctx, place_of_supply: str) -> bool:
    return place_of_supply == ctx.config.company.state_code


def _priced_lines(ctx: Ctx, lines: list[S.LineIn], pos: str) -> list[tuple[Item, S.LineIn, Decimal, LineTax]]:
    intra = _intra(ctx, pos)
    out = []
    for ln in lines:
        item = _resolve_item(ctx, ln)
        rate = ln.rate if ln.rate is not None else item.rate
        out.append((item, ln, rate, line_tax(ln.qty, rate, ln.discount_pct, item.gst_rate, intra)))
    return out


def _fill_doc(
    doc: Any,
    priced: list[tuple[Item, S.LineIn, Decimal, LineTax]],
    line_cls: type,
    round_rupee: bool,
    tenant_id: uuid.UUID,
    extra_line: dict[str, Any] | None = None,
) -> None:
    t = totals([p[3] for p in priced], round_rupee)
    doc.subtotal, doc.cgst, doc.sgst, doc.igst = t.subtotal, t.cgst, t.sgst, t.igst
    doc.round_off, doc.grand_total = t.round_off, t.grand_total
    for i, (item, ln, rate, tax) in enumerate(priced, start=1):
        doc.lines.append(
            line_cls(
                tenant_id=tenant_id,
                line_no=i,
                item_id=item.id,
                description=ln.description or item.name,
                hsn=item.hsn,
                qty=ln.qty,
                rate=rate,
                discount_pct=ln.discount_pct,
                gst_rate=item.gst_rate,
                taxable=tax.taxable,
                cgst=tax.cgst,
                sgst=tax.sgst,
                igst=tax.igst,
                **(extra_line or {}),
            )
        )


def split_charges(
    weights: list[tuple[Decimal, Decimal]], charges: list[S.ChargeIn], intra: bool
) -> list[tuple[S.ChargeIn, Decimal, LineTax]]:
    """Spread each charge over the GST rates of the goods, in proportion to their taxable value.

    ``weights`` holds (gst rate, taxable value) for every goods line. Freight or packing
    billed with goods is part of their value (section 15 of the CGST Act), so it takes the
    rate of the goods it goes with. The last rate takes any rounding difference.
    """
    if not charges:
        return []
    by_rate: dict[Decimal, Decimal] = {}
    for gst_rate, taxable in weights:
        by_rate[gst_rate] = by_rate.get(gst_rate, ZERO) + taxable
    base = sum(by_rate.values(), ZERO)
    if base <= 0:
        raise InvalidInput("charges need goods on the same document to take their GST rate from")
    rates = sorted(by_rate)
    out = []
    for ch in charges:
        left = ch.amount
        for i, r in enumerate(rates):
            part = left if i == len(rates) - 1 else money(ch.amount * by_rate[r] / base)
            left -= part
            if part:
                out.append((ch, r, line_tax(Decimal("1"), part, ZERO, r, intra)))
    return out


def add_charges(doc: SalesInvoice, rows: list[tuple[S.ChargeIn, Decimal, LineTax]], tenant_id: uuid.UUID) -> None:
    for n, (ch, r, tax) in enumerate(rows, start=1):
        doc.charges.append(
            SalesInvoiceCharge(
                tenant_id=tenant_id,
                line_no=n,
                kind=ch.kind,
                description=ch.description or ch.kind.capitalize(),
                gst_rate=r,
                taxable=tax.taxable,
                cgst=tax.cgst,
                sgst=tax.sgst,
                igst=tax.igst,
            )
        )


def _set_totals(doc: Any, taxes: list[LineTax], round_rupee: bool) -> None:
    t = totals(taxes, round_rupee)
    doc.subtotal, doc.cgst, doc.sgst, doc.igst = t.subtotal, t.cgst, t.sgst, t.igst
    doc.round_off, doc.grand_total = t.round_off, t.grand_total


def _doc_result(doc: Any) -> dict[str, Any]:
    return {"id": str(doc.id), "number": doc.number, "status": doc.status, "grand_total": str(doc.grand_total)}


def ensure_accounts(ctx: Ctx) -> None:
    """Companies set up before an account was added to their pack get it on first use."""
    from ..ledger.models import Account
    from ..ledger.service import seed_accounts

    m = ctx.config.coa.mapping
    want = {m[k] for k in ("freight_income", "sales_returns") if k in m}
    have = set(ctx.session.execute(select(Account.code).where(Account.code.in_(want))).scalars())
    if want - have:
        seed_accounts(ctx, ctx.config)


def exposure(ctx: Ctx, customer_id: uuid.UUID, *, exclude_so: uuid.UUID | None = None) -> Decimal:
    """Outstanding on posted invoices plus the uninvoiced value of open sales orders."""
    outstanding = ctx.session.execute(
        select(func.coalesce(func.sum(SalesInvoice.outstanding), 0)).where(
            SalesInvoice.customer_id == customer_id, SalesInvoice.status.in_(UNPAID)
        )
    ).scalar_one()
    q = select(SalesOrder).where(SalesOrder.customer_id == customer_id, SalesOrder.status.in_(OPEN_SO))
    if exclude_so is not None:
        q = q.where(SalesOrder.id != exclude_so)
    pending = ZERO
    for so in ctx.session.execute(q).scalars():
        if so.subtotal:
            open_taxable = sum((ln.taxable * (ln.qty - ln.invoiced_qty) / ln.qty for ln in so.lines if ln.qty), ZERO)
            pending += money(so.grand_total * open_taxable / so.subtotal)
    # Advances and open credit notes reduce what the customer owes.
    credit = (
        ctx.session.execute(
            select(func.coalesce(func.sum(Payment.unallocated), 0)).where(Payment.customer_id == customer_id)
        ).scalar_one()
        + ctx.session.execute(
            select(func.coalesce(func.sum(CreditNote.unapplied), 0)).where(
                CreditNote.customer_id == customer_id, CreditNote.status == "open"
            )
        ).scalar_one()
    )
    return Decimal(outstanding) + pending - Decimal(credit)


# ------------------------------------------------------------------ customers and items


@command("o2c.create_customer", stage="draft", doc_type="customer")
def create_customer(ctx: Ctx, inp: S.CreateCustomer) -> dict[str, Any]:
    """Create a customer. The GST state comes from the GSTIN when one is given."""
    if inp.gstin and ctx.session.execute(select(Customer.id).where(Customer.gstin == inp.gstin)).first():
        raise InvalidState(f"a customer with GSTIN {inp.gstin} already exists")
    c = Customer(
        tenant_id=ctx.tenant_id,
        code=next_number(ctx, "customer"),
        name=inp.name,
        gstin=inp.gstin,
        state_code=inp.state_code,
        email=inp.email,
        phone=inp.phone,
        billing_address=inp.billing_address,
        credit_limit=inp.credit_limit,
        payment_terms_days=inp.payment_terms_days,
        aliases=[a.strip() for a in inp.aliases if a.strip()],
        extra=_validate_extra(ctx, "customer", inp.extra),
    )
    ctx.session.add(c)
    ctx.session.flush()
    return {"id": str(c.id), "number": c.code, "status": "active"}


@command("o2c.update_customer", stage="draft", doc_type="customer")
def update_customer(ctx: Ctx, inp: S.UpdateCustomer) -> dict[str, Any]:
    """Update a customer's contact details, terms, aliases or custom fields."""
    c = _get(ctx, Customer, inp.customer_id, "customer", lock=True)
    for f in ("name", "email", "phone", "billing_address", "payment_terms_days", "aliases"):
        v = getattr(inp, f)
        if v is not None:
            setattr(c, f, v)
    if inp.extra is not None:
        c.extra = _validate_extra(ctx, "customer", inp.extra)
    return {"id": str(c.id), "number": c.code, "status": "active"}


@command(
    "o2c.set_credit_limit",
    stage="commit",
    doc_type="customer",
    rule_vars=lambda ctx, inp: {"new_limit": inp.new_limit},
    amount=lambda ctx, inp: inp.new_limit,
    title=lambda ctx, inp: f"Set credit limit to {inr(round(inp.new_limit))}",
)
def set_credit_limit(ctx: Ctx, inp: S.SetCreditLimit) -> dict[str, Any]:
    """Change a customer's credit limit. Zero means no limit is checked."""
    c = _get(ctx, Customer, inp.customer_id, "customer", lock=True)
    old = c.credit_limit
    c.credit_limit = inp.new_limit
    return {
        "id": str(c.id),
        "number": c.code,
        "status": "active",
        "old_limit": str(old),
        "new_limit": str(inp.new_limit),
    }


def _hold_title(ctx: Ctx, inp: S.SetCreditHold) -> str:
    c = ctx.session.get(Customer, inp.customer_id)
    name = c.name if c else "customer"
    return f"{'Put' if inp.hold else 'Release'} credit hold on {name}"


@command("o2c.set_credit_hold", stage="commit", doc_type="customer", title=_hold_title)
def set_credit_hold(ctx: Ctx, inp: S.SetCreditHold) -> dict[str, Any]:
    """Put a customer on credit hold (new orders need finance approval) or release the hold."""
    c = _get(ctx, Customer, inp.customer_id, "customer", lock=True)
    c.credit_hold = inp.hold
    return {"id": str(c.id), "number": c.code, "status": "on_hold" if inp.hold else "active"}


@command("o2c.create_item", stage="draft", doc_type="item")
def create_item(ctx: Ctx, inp: S.CreateItem) -> dict[str, Any]:
    """Create a sellable item with its HSN code, unit, price and GST rate."""
    _check_gst_rate(ctx, inp.gst_rate)
    if ctx.session.execute(select(Item.id).where(func.lower(Item.sku) == inp.sku.lower())).first():
        raise InvalidState(f"SKU {inp.sku} already exists")
    it = Item(
        tenant_id=ctx.tenant_id,
        sku=inp.sku,
        name=inp.name,
        hsn=inp.hsn,
        uom=inp.uom.upper(),
        rate=inp.rate,
        gst_rate=inp.gst_rate,
        extra=_validate_extra(ctx, "item", inp.extra),
        is_stock_item=not inp.hsn.startswith("99"),  # SAC codes (99xx) are services, never stocked
    )
    ctx.session.add(it)
    ctx.session.flush()
    return {"id": str(it.id), "number": it.sku, "status": "active"}


@command("o2c.update_item", stage="draft", doc_type="item")
def update_item(ctx: Ctx, inp: S.UpdateItem) -> dict[str, Any]:
    """Update an item's name, list price, GST rate or custom fields."""
    it = _get(ctx, Item, inp.item_id, "item", lock=True)
    if inp.gst_rate is not None:
        _check_gst_rate(ctx, inp.gst_rate)
        it.gst_rate = inp.gst_rate
    if inp.name is not None:
        it.name = inp.name
    if inp.rate is not None:
        it.rate = inp.rate
    if inp.extra is not None:
        it.extra = _validate_extra(ctx, "item", inp.extra)
    return {"id": str(it.id), "number": it.sku, "status": "active"}


# ------------------------------------------------------------------ quotes


def _quote_amount(ctx: Ctx, inp: Any) -> Decimal | None:
    if hasattr(inp, "lines"):
        cust = ctx.session.get(Customer, inp.customer_id)
        if cust is None:
            return None
        priced = _priced_lines(ctx, inp.lines, cust.state_code)
        return totals([p[3] for p in priced], ctx.config.gst.round_grand_total).grand_total
    q = ctx.session.get(Quote, inp.quote_id)
    return q.grand_total if q else None


@command(
    "o2c.create_quote", stage="draft", doc_type="quote", amount=_quote_amount, title=lambda ctx, inp: "Draft quote"
)
def create_quote(ctx: Ctx, inp: S.CreateQuote) -> dict[str, Any]:
    """Create a draft quote for a customer. Prices default to the item list price."""
    cust = _get(ctx, Customer, inp.customer_id, "customer")
    on = inp.date or ctx.today
    q = Quote(
        tenant_id=ctx.tenant_id,
        number=next_number(ctx, "quote", on),
        date=on,
        valid_until=on + timedelta(days=inp.valid_days),
        customer_id=cust.id,
        place_of_supply=cust.state_code,
        notes=inp.notes,
        created_by=ctx.actor.key,
    )
    _fill_doc(
        q, _priced_lines(ctx, inp.lines, cust.state_code), QuoteLine, ctx.config.gst.round_grand_total, ctx.tenant_id
    )
    ctx.session.add(q)
    ctx.session.flush()
    return _doc_result(q)


def _quote_vars(ctx: Ctx, inp: S.QuoteRef) -> dict[str, Any]:
    q = ctx.session.get(Quote, inp.quote_id)
    if q is None:
        return {"max_discount_pct": ZERO, "grand_total": ZERO}
    return {"max_discount_pct": max((ln.discount_pct for ln in q.lines), default=ZERO), "grand_total": q.grand_total}


def _quote_title(ctx: Ctx, inp: S.QuoteRef) -> str:
    q = ctx.session.get(Quote, inp.quote_id)
    return f"Send quote {q.number}" if q else "Send quote"


@command(
    "o2c.send_quote",
    stage="commit",
    effect="external",
    doc_type="quote",
    rule_vars=_quote_vars,
    amount=_quote_amount,
    title=_quote_title,
)
def send_quote(ctx: Ctx, inp: S.QuoteRef) -> dict[str, Any]:
    """Mark a draft quote as sent and queue it to the customer's email."""
    q = _get(ctx, Quote, inp.quote_id, "quote", lock=True)
    if q.status != "draft":
        raise InvalidState(f"quote {q.number} is {q.status}, not draft")
    cust = _get(ctx, Customer, q.customer_id, "customer")
    q.status = "sent"
    if cust.email:
        ctx.session.add(
            OutboundMessage(
                tenant_id=ctx.tenant_id,
                to_address=cust.email,
                subject=f"Quotation {q.number}",
                body=(
                    f"Dear {cust.name},\n\nPlease find our quotation {q.number} for {inr(q.grand_total)}, "
                    f"valid until {q.valid_until:%d %b %Y}.\n\nRegards,\n{ctx.config.company.legal_name}"
                ),
                doc_type="quote",
                doc_id=str(q.id),
                created_by=ctx.actor.key,
            )
        )
    return _doc_result(q)


@command("o2c.accept_quote", stage="commit", doc_type="quote")
def accept_quote(ctx: Ctx, inp: S.QuoteRef) -> dict[str, Any]:
    """Record that the customer accepted a quote and create a draft sales order from it."""
    q = _get(ctx, Quote, inp.quote_id, "quote", lock=True)
    if q.status not in ("draft", "sent"):
        raise InvalidState(f"quote {q.number} is {q.status}")
    if q.valid_until < ctx.today:
        raise InvalidState(f"quote {q.number} expired on {q.valid_until}")
    q.status = "accepted"
    so = SalesOrder(
        tenant_id=ctx.tenant_id,
        number=next_number(ctx, "sales_order"),
        date=ctx.today,
        customer_id=q.customer_id,
        quote_id=q.id,
        place_of_supply=q.place_of_supply,
        notes=q.notes,
        source="quote",
        created_by=ctx.actor.key,
        subtotal=q.subtotal,
        cgst=q.cgst,
        sgst=q.sgst,
        igst=q.igst,
        round_off=q.round_off,
        grand_total=q.grand_total,
    )
    for ln in q.lines:
        so.lines.append(
            SalesOrderLine(
                tenant_id=ctx.tenant_id,
                line_no=ln.line_no,
                item_id=ln.item_id,
                description=ln.description,
                hsn=ln.hsn,
                qty=ln.qty,
                rate=ln.rate,
                discount_pct=ln.discount_pct,
                gst_rate=ln.gst_rate,
                taxable=ln.taxable,
                cgst=ln.cgst,
                sgst=ln.sgst,
                igst=ln.igst,
            )
        )
    ctx.session.add(so)
    ctx.session.flush()
    return {**_doc_result(q), "sales_order_id": str(so.id), "sales_order_number": so.number}


@command("o2c.reject_quote", stage="commit", doc_type="quote")
def reject_quote(ctx: Ctx, inp: S.RejectQuote) -> dict[str, Any]:
    """Record that the customer declined a quote."""
    q = _get(ctx, Quote, inp.quote_id, "quote", lock=True)
    if q.status not in ("draft", "sent"):
        raise InvalidState(f"quote {q.number} is {q.status}")
    q.status = "rejected"
    if inp.reason:
        q.notes = (q.notes + "\n" if q.notes else "") + f"Rejected: {inp.reason}"
    return _doc_result(q)


# ------------------------------------------------------------------ sales orders


def _so_amount(ctx: Ctx, inp: Any) -> Decimal | None:
    if hasattr(inp, "lines"):
        cust = ctx.session.get(Customer, inp.customer_id)
        if cust is None:
            return None
        return totals(
            [p[3] for p in _priced_lines(ctx, inp.lines, cust.state_code)], ctx.config.gst.round_grand_total
        ).grand_total
    so = ctx.session.get(SalesOrder, inp.sales_order_id)
    return so.grand_total if so else None


def _so_title(ctx: Ctx, inp: Any) -> str:
    if hasattr(inp, "sales_order_id"):
        so = ctx.session.get(SalesOrder, inp.sales_order_id)
        cust = ctx.session.get(Customer, so.customer_id) if so else None
        return f"Confirm order {so.number} from {cust.name}" if so and cust else "Confirm a sales order"
    cust = ctx.session.get(Customer, inp.customer_id)
    return f"New sales order for {cust.name}" if cust else "New sales order"


@command("o2c.create_sales_order", stage="draft", doc_type="sales_order", amount=_so_amount, title=_so_title)
def create_sales_order(ctx: Ctx, inp: S.CreateSalesOrder) -> dict[str, Any]:
    """Create a draft sales order for a customer."""
    cust = _get(ctx, Customer, inp.customer_id, "customer")
    if not cust.is_active:
        raise InvalidState(f"customer {cust.name} is inactive")
    on = inp.date or ctx.today
    if inp.delivery_date and inp.delivery_date < on:
        raise InvalidInput("delivery date is before the order date")
    so = SalesOrder(
        tenant_id=ctx.tenant_id,
        number=next_number(ctx, "sales_order", on),
        date=on,
        customer_id=cust.id,
        place_of_supply=cust.state_code,
        delivery_date=inp.delivery_date,
        customer_ref=inp.customer_ref,
        notes=inp.notes,
        source=inp.source,
        created_by=ctx.actor.key,
    )
    _fill_doc(
        so,
        _priced_lines(ctx, inp.lines, cust.state_code),
        SalesOrderLine,
        ctx.config.gst.round_grand_total,
        ctx.tenant_id,
    )
    ctx.session.add(so)
    ctx.session.flush()
    return _doc_result(so)


def _so_vars(ctx: Ctx, inp: S.SalesOrderRef) -> dict[str, Any]:
    so = ctx.session.get(SalesOrder, inp.sales_order_id)
    if so is None:
        return {"grand_total": ZERO, "credit_exceeded": False, "on_credit_hold": False, "exposure_after": ZERO}
    cust = ctx.session.get(Customer, so.customer_id)
    assert cust is not None
    after = exposure(ctx, cust.id, exclude_so=so.id) + so.grand_total
    return {
        "grand_total": so.grand_total,
        "exposure_after": after,
        "credit_limit": cust.credit_limit,
        "credit_exceeded": bool(cust.credit_limit > 0 and after > cust.credit_limit),
        "on_credit_hold": cust.credit_hold,
    }


@command(
    "o2c.submit_sales_order",
    stage="commit",
    doc_type="sales_order",
    rule_vars=_so_vars,
    amount=_so_amount,
    title=_so_title,
)
def submit_sales_order(ctx: Ctx, inp: S.SalesOrderRef) -> dict[str, Any]:
    """Confirm a draft sales order so it can be delivered and invoiced."""
    so = _get(ctx, SalesOrder, inp.sales_order_id, "sales order", lock=True)
    if so.status != "draft":
        raise InvalidState(f"sales order {so.number} is {so.status}, not draft")
    so.status = "open"
    return _doc_result(so)


@command("o2c.cancel_sales_order", stage="commit", effect="destructive", doc_type="sales_order")
def cancel_sales_order(ctx: Ctx, inp: S.CancelSalesOrder) -> dict[str, Any]:
    """Cancel a sales order that has nothing delivered or invoiced."""
    so = _get(ctx, SalesOrder, inp.sales_order_id, "sales order", lock=True)
    if so.status not in ("draft", "open"):
        raise InvalidState(f"sales order {so.number} is {so.status}")
    if any(ln.delivered_qty or ln.invoiced_qty for ln in so.lines):
        raise InvalidState(f"sales order {so.number} has deliveries or invoices")
    so.status = "cancelled"
    so.notes = (so.notes + "\n" if so.notes else "") + f"Cancelled: {inp.reason}"
    return _doc_result(so)


def _refresh_so_status(ctx: Ctx, so: SalesOrder) -> None:
    if so.status == "cancelled":
        return
    # An order billed before its goods left is not finished: they still have to be sent. A
    # service has nothing to send, nor has a company that keeps no stock.
    to_send = []
    if ctx.config.inventory.enabled:
        items = (ctx.session.get(Item, ln.item_id) for ln in so.lines)
        to_send = [ln for ln, it in zip(so.lines, items, strict=True) if it is not None and it.is_stock_item]
    billed = all(ln.invoiced_qty >= ln.qty for ln in so.lines)
    if billed and all(ln.delivered_qty >= ln.qty for ln in to_send):
        so.status = "completed"
    elif all(ln.delivered_qty >= ln.qty for ln in so.lines):
        so.status = "delivered"
    elif any(ln.delivered_qty > 0 for ln in so.lines):
        so.status = "partly_delivered"
    elif so.status != "draft":
        so.status = "open"


# ------------------------------------------------------------------ deliveries


@command("o2c.create_delivery", stage="draft", doc_type="delivery")
def create_delivery(ctx: Ctx, inp: S.CreateDelivery) -> dict[str, Any]:
    """Create a draft delivery note. Without lines it ships everything still pending."""
    so = _get(ctx, SalesOrder, inp.sales_order_id, "sales order", lock=True)
    if so.status not in ("open", "partly_delivered"):
        raise InvalidState(f"sales order {so.number} is {so.status}; only open orders can be delivered")
    by_id = {ln.id: ln for ln in so.lines}
    wanted = inp.lines or [
        S.DeliveryLineIn(so_line_id=ln.id, qty=ln.qty - ln.delivered_qty)
        for ln in so.lines
        if ln.qty > ln.delivered_qty
    ]
    if not wanted:
        raise InvalidState(f"nothing left to deliver on {so.number}")
    on = inp.date or ctx.today
    wh_id = None
    if ctx.config.inventory.enabled:
        from ..inv import service as stock

        wh_id = stock.warehouse(ctx, inp.warehouse).id
    elif inp.warehouse:
        raise InvalidInput("this company does not keep inventory, so a delivery has no warehouse")
    dn = Delivery(
        tenant_id=ctx.tenant_id,
        number=next_number(ctx, "delivery", on),
        date=on,
        sales_order_id=so.id,
        customer_id=so.customer_id,
        transporter=inp.transporter,
        vehicle_no=inp.vehicle_no,
        warehouse_id=wh_id,
        created_by=ctx.actor.key,
    )
    for i, w in enumerate(wanted, start=1):
        sol = by_id.get(w.so_line_id)
        if sol is None:
            raise InvalidInput("delivery line does not belong to this sales order")
        if w.qty > sol.qty - sol.delivered_qty:
            raise InvalidInput(f"line {sol.line_no}: only {sol.qty - sol.delivered_qty} left to deliver")
        dn.lines.append(
            DeliveryLine(
                tenant_id=ctx.tenant_id,
                line_no=i,
                so_line_id=sol.id,
                item_id=sol.item_id,
                qty=w.qty,
                batch_no=getattr(w, "batch_no", None),
            )
        )
    ctx.session.add(dn)
    ctx.session.flush()
    return {"id": str(dn.id), "number": dn.number, "status": dn.status}


@command("o2c.submit_delivery", stage="commit", doc_type="delivery")
def submit_delivery(ctx: Ctx, inp: S.DeliveryRef) -> dict[str, Any]:
    """Confirm goods have left: updates delivered quantities on the sales order, and when the
    company keeps inventory, takes the goods out of stock and posts their cost."""
    dn = _get(ctx, Delivery, inp.delivery_id, "delivery", lock=True)
    if dn.status != "draft":
        raise InvalidState(f"delivery {dn.number} is {dn.status}")
    so = _get(ctx, SalesOrder, dn.sales_order_id, "sales order", lock=True)
    by_id = {ln.id: ln for ln in so.lines}
    for dl in dn.lines:
        sol = by_id[dl.so_line_id]
        if sol.delivered_qty + dl.qty > sol.qty:
            raise InvalidState(f"line {sol.line_no} would be over-delivered")
        sol.delivered_qty += dl.qty
    cost = None
    if ctx.config.inventory.enabled:
        from ..inv.commands import delivery_cost

        cost = delivery_cost(ctx, dn)
    dn.status = "submitted"
    _refresh_so_status(ctx, so)
    out: dict[str, Any] = {"id": str(dn.id), "number": dn.number, "status": dn.status, "sales_order_status": so.status}
    if cost is not None:
        out["cost"] = cost
    return out


# ------------------------------------------------------------------ invoices


@command("o2c.create_invoice", stage="draft", doc_type="invoice")
def create_invoice(ctx: Ctx, inp: S.CreateInvoice) -> dict[str, Any]:
    """Create a draft GST invoice from a sales order (delivered or ordered quantity) or from lines."""
    on = inp.date or ctx.today
    if inp.sales_order_id is not None:
        so = _get(ctx, SalesOrder, inp.sales_order_id, "sales order", lock=True)
        if so.status in ("draft", "cancelled", "completed"):
            raise InvalidState(f"sales order {so.number} is {so.status}")
        cust = _get(ctx, Customer, so.customer_id, "customer")
        draft_qty: dict[uuid.UUID, Decimal] = {}
        for d_line in ctx.session.execute(
            select(SalesInvoiceLine)
            .join(SalesInvoice)
            .where(SalesInvoice.sales_order_id == so.id, SalesInvoice.status == "draft")
        ).scalars():
            if d_line.so_line_id:
                draft_qty[d_line.so_line_id] = draft_qty.get(d_line.so_line_id, ZERO) + d_line.qty
        picks: list[tuple[SalesOrderLine, Decimal]] = []
        for ln in so.lines:
            base = ln.delivered_qty if inp.basis == "delivered" else ln.qty
            q = base - ln.invoiced_qty - draft_qty.get(ln.id, ZERO)
            if q > 0:
                picks.append((ln, q))
        if not picks:
            raise InvalidState(f"nothing to invoice on {so.number} ({inp.basis} basis)")
        intra = _intra(ctx, so.place_of_supply)
        inv = SalesInvoice(
            tenant_id=ctx.tenant_id,
            number="DRAFT",
            date=on,
            customer_id=cust.id,
            sales_order_id=so.id,
            place_of_supply=so.place_of_supply,
            due_date=on + timedelta(days=cust.payment_terms_days),
            notes=inp.notes,
            created_by=ctx.actor.key,
        )
        taxes = []
        for i, (ln, q) in enumerate(picks, start=1):
            tax = line_tax(q, ln.rate, ln.discount_pct, ln.gst_rate, intra)
            taxes.append(tax)
            inv.lines.append(
                SalesInvoiceLine(
                    tenant_id=ctx.tenant_id,
                    line_no=i,
                    item_id=ln.item_id,
                    so_line_id=ln.id,
                    description=ln.description,
                    hsn=ln.hsn,
                    qty=q,
                    rate=ln.rate,
                    discount_pct=ln.discount_pct,
                    gst_rate=ln.gst_rate,
                    taxable=tax.taxable,
                    cgst=tax.cgst,
                    sgst=tax.sgst,
                    igst=tax.igst,
                )
            )
        rows = split_charges([(il.gst_rate, il.taxable) for il in inv.lines], inp.charges, intra)
        add_charges(inv, rows, ctx.tenant_id)
        _set_totals(inv, taxes + [r[2] for r in rows], ctx.config.gst.round_grand_total)
    else:
        cust = _get(ctx, Customer, inp.customer_id, "customer")  # type: ignore[arg-type]
        inv = SalesInvoice(
            tenant_id=ctx.tenant_id,
            number="DRAFT",
            date=on,
            customer_id=cust.id,
            place_of_supply=cust.state_code,
            due_date=on + timedelta(days=cust.payment_terms_days),
            notes=inp.notes,
            created_by=ctx.actor.key,
        )
        priced = _priced_lines(ctx, inp.lines or [], cust.state_code)
        _fill_doc(inv, priced, SalesInvoiceLine, ctx.config.gst.round_grand_total, ctx.tenant_id)
        if inp.charges:
            rows = split_charges(
                [(il.gst_rate, il.taxable) for il in inv.lines], inp.charges, _intra(ctx, cust.state_code)
            )
            add_charges(inv, rows, ctx.tenant_id)
            _set_totals(inv, [p[3] for p in priced] + [r[2] for r in rows], ctx.config.gst.round_grand_total)
    # Draft invoices get a temporary number; the legal GST number is assigned on submit so
    # the series stays gap-free.
    inv.number = f"DRAFT-{uuid.uuid4().hex[:8].upper()}"
    ctx.session.add(inv)
    ctx.session.flush()
    return _doc_result(inv)


def _inv_amount(ctx: Ctx, inp: S.InvoiceRef) -> Decimal | None:
    inv = ctx.session.get(SalesInvoice, inp.invoice_id)
    return inv.grand_total if inv else None


@command("o2c.submit_invoice", stage="commit", doc_type="invoice", amount=_inv_amount)
def submit_invoice(ctx: Ctx, inp: S.InvoiceRef) -> dict[str, Any]:
    """Post a draft invoice: assigns the GST invoice number and books receivable, sales and output GST."""
    inv = _get(ctx, SalesInvoice, inp.invoice_id, "invoice", lock=True)
    if inv.status != "draft":
        raise InvalidState(f"invoice {inv.number} is {inv.status}, not draft")
    if inv.grand_total <= 0:
        raise InvalidState("an invoice must be for a positive amount")
    debit_note = inv.doc_kind == "debit_note"
    inv.number = next_number(ctx, "sales_debit_note" if debit_note else "invoice", inv.date)
    m = ctx.config.coa.mapping
    charged = inv.charges_taxable
    if charged:
        ensure_accounts(ctx)
    lines = [
        gl.Line(m["receivable"], debit=inv.grand_total, party_type="customer", party_id=inv.customer_id),
        gl.Line(m["sales"], credit=inv.subtotal - charged),
        gl.Line(m.get("freight_income", m["sales"]), credit=charged),
        gl.Line(m["cgst_out"], credit=inv.cgst),
        gl.Line(m["sgst_out"], credit=inv.sgst),
        gl.Line(m["igst_out"], credit=inv.igst),
    ]
    if inv.round_off > 0:
        lines.append(gl.Line(m["round_off"], credit=inv.round_off))
    elif inv.round_off < 0:
        lines.append(gl.Line(m["round_off"], debit=-inv.round_off))
    memo = f"Debit note {inv.number}" if debit_note else f"Sales invoice {inv.number}"
    je = gl.post(ctx, on=inv.date, memo=memo, lines=lines, source_type="invoice", source_id=str(inv.id))
    inv.journal_entry_id = je.id
    inv.status = "unpaid"
    inv.outstanding = inv.grand_total
    cost = None
    if ctx.config.inventory.enabled and not inv.sales_order_id and not debit_note:
        from ..inv import service as stock  # an invoice without an order is its own delivery

        cost = stock.ship_invoice(ctx, inv)
    if inv.sales_order_id:
        so = _get(ctx, SalesOrder, inv.sales_order_id, "sales order", lock=True)
        by_id = {ln.id: ln for ln in so.lines}
        for il in inv.lines:
            if il.so_line_id:
                by_id[il.so_line_id].invoiced_qty += il.qty
        _refresh_so_status(ctx, so)
    out = {**_doc_result(inv), "journal_entry": je.number}
    if cost is not None:
        out["cost"] = cost
    return out


@command(
    "o2c.cancel_invoice",
    stage="commit",
    effect="destructive",
    doc_type="invoice",
    amount=_inv_amount,
    title=lambda ctx, inp: "Cancel posted invoice",
)
def cancel_invoice(ctx: Ctx, inp: S.CancelInvoice) -> dict[str, Any]:
    """Cancel an unpaid posted invoice by reversing its journal entry. Drafts are simply cancelled."""
    inv = _get(ctx, SalesInvoice, inp.invoice_id, "invoice", lock=True)
    notes = ctx.session.execute(
        select(func.count()).where(CreditNote.invoice_id == inv.id, CreditNote.status != "cancelled")
    ).scalar_one()
    debits = ctx.session.execute(
        select(func.count()).where(SalesInvoice.against_invoice_id == inv.id, SalesInvoice.status != "cancelled")
    ).scalar_one()
    if notes or debits:
        raise InvalidState(f"invoice {inv.number} has credit or debit notes against it; cancel those first")
    if inv.status not in ("draft", "unpaid"):
        raise InvalidState(f"invoice {inv.number} is {inv.status}; reverse its receipts first")
    if inv.status == "unpaid" and inv.outstanding != inv.grand_total:
        raise InvalidState(f"invoice {inv.number} has receipts allocated")
    rev = None
    if inv.status == "unpaid":
        from ..gst import service as gst_service  # a reported IRN has to be cancelled on the portal first

        gst_service.before_invoice_cancel(ctx, inv, inp.reason)
    if inv.journal_entry_id:
        rev = gl.reverse(ctx, inv.journal_entry_id, on=ctx.today, memo=f"Cancel {inv.number}: {inp.reason}")
        if ctx.config.inventory.enabled and not inv.sales_order_id and inv.doc_kind == "invoice":
            from ..inv import service as stock

            stock.unship_invoice(ctx, inv, on=ctx.today)
        if inv.sales_order_id:
            so = _get(ctx, SalesOrder, inv.sales_order_id, "sales order", lock=True)
            by_id = {ln.id: ln for ln in so.lines}
            for il in inv.lines:
                if il.so_line_id:
                    by_id[il.so_line_id].invoiced_qty -= il.qty
            _refresh_so_status(ctx, so)
    inv.status = "cancelled"
    inv.outstanding = ZERO
    inv.notes = (inv.notes + "\n" if inv.notes else "") + f"Cancelled: {inp.reason}"
    return {**_doc_result(inv), "reversal": rev.number if rev else None}


# ------------------------------------------------------------------ receipts


@command(
    "o2c.record_payment",
    stage="commit",
    doc_type="payment",
    amount=lambda ctx, inp: inp.amount,
    title=lambda ctx, inp: f"Record receipt of {inr(inp.amount)}",
)
def record_payment(ctx: Ctx, inp: S.RecordPayment) -> dict[str, Any]:
    """Record money received and allocate it to invoices (oldest first unless allocations are given)."""
    cust = _get(ctx, Customer, inp.customer_id, "customer")
    on = inp.date or ctx.today
    open_invs = list(
        ctx.session.execute(
            select(SalesInvoice)
            .where(SalesInvoice.customer_id == cust.id, SalesInvoice.status.in_(UNPAID))
            .order_by(SalesInvoice.due_date, SalesInvoice.number)
            .with_for_update()
        ).scalars()
    )
    by_id = {i.id: i for i in open_invs}
    plan: list[tuple[SalesInvoice, Decimal]] = []
    settled = inp.amount + inp.tds_amount  # money received plus tax the customer deducted
    if inp.allocations:
        total = sum((a.amount for a in inp.allocations), ZERO)
        if total > settled:
            raise InvalidInput("allocations add up to more than the amount received plus TDS")
        for a in inp.allocations:
            inv = by_id.get(a.invoice_id)
            if inv is None:
                raise InvalidInput("allocation to an invoice that is not open for this customer")
            if a.amount > inv.outstanding:
                raise InvalidInput(f"allocation of {a.amount} exceeds {inv.number} outstanding {inv.outstanding}")
            plan.append((inv, a.amount))
    elif not inp.on_account:
        left = settled
        for inv in open_invs:
            if left <= 0:
                break
            take = min(left, inv.outstanding)
            plan.append((inv, take))
            left -= take
    allocated = sum((amt for _, amt in plan), ZERO)
    pay = Payment(
        id=uuid.uuid4(),
        tenant_id=ctx.tenant_id,
        number=next_number(ctx, "payment", on),
        date=on,
        customer_id=cust.id,
        amount=inp.amount,
        unallocated=settled - allocated,
        tds_amount=inp.tds_amount,
        tds_section=inp.tds_section if inp.tds_amount > 0 else None,
        mode=inp.mode,
        reference=inp.reference,
        created_by=ctx.actor.key,
    )
    for inv, amt in plan:
        pay.allocations.append(PaymentAllocation(tenant_id=ctx.tenant_id, invoice_id=inv.id, amount=amt))
        inv.outstanding -= amt
        inv.status = "paid" if inv.outstanding == 0 else "partly_paid"
    m = ctx.config.coa.mapping
    lines = [gl.Line(m["cash"] if inp.mode == "cash" else m["bank"], debit=inp.amount)]
    if inp.tds_amount > 0:
        if "tds_receivable" not in m:
            raise InvalidState("the chart of accounts has no TDS receivable account")
        lines.append(gl.Line(m["tds_receivable"], debit=inp.tds_amount))
    lines.append(gl.Line(m["receivable"], credit=settled, party_type="customer", party_id=cust.id))
    je = gl.post(
        ctx,
        on=on,
        memo=f"Receipt {pay.number} from {cust.name}"
        + (f" (TDS {inp.tds_section} {inr(inp.tds_amount)})" if inp.tds_amount > 0 else ""),
        lines=lines,
        source_type="payment",
        source_id=str(pay.id),
    )
    pay.journal_entry_id = je.id
    ctx.session.add(pay)
    ctx.session.flush()
    ticked = False
    if inp.bank_line_id is not None:
        from ..conn import service as bank  # local: conn reads sales, not the other way round

        ticked = bank.settle(ctx, inp.bank_line_id, je)
    return {
        "id": str(pay.id),
        "number": pay.number,
        "status": "posted",
        "bank_line_matched": ticked,
        "allocated": str(allocated),
        "unallocated": str(pay.unallocated),
        "tds_amount": str(pay.tds_amount),
        "journal_entry": je.number,
    }


def _reminder_title(ctx: Ctx, inp: S.SendReminder) -> str:
    c = ctx.session.get(Customer, inp.customer_id)
    return f"Payment reminder to {c.name}" if c else "Payment reminder"


def _reminder_amount(ctx: Ctx, inp: S.SendReminder) -> Decimal | None:
    return ctx.session.execute(
        select(func.coalesce(func.sum(SalesInvoice.outstanding), 0)).where(SalesInvoice.id.in_(inp.invoice_ids))
    ).scalar_one()


@command(
    "o2c.send_reminder",
    stage="commit",
    effect="external",
    doc_type="customer",
    title=_reminder_title,
    amount=_reminder_amount,
)
def send_reminder(ctx: Ctx, inp: S.SendReminder) -> dict[str, Any]:
    """Queue a payment reminder email to a customer about specific unpaid invoices."""
    cust = _get(ctx, Customer, inp.customer_id, "customer")
    if not cust.email:
        raise InvalidState(f"{cust.name} has no email address")
    invs = list(
        ctx.session.execute(
            select(SalesInvoice).where(SalesInvoice.id.in_(inp.invoice_ids)).with_for_update()
        ).scalars()
    )
    if len(invs) != len(set(inp.invoice_ids)):
        raise InvalidInput("one or more invoices were not found")
    for inv in invs:
        if inv.customer_id != cust.id:
            raise InvalidInput(f"invoice {inv.number} belongs to another customer")
        if inv.status not in UNPAID:
            raise InvalidState(f"invoice {inv.number} is {inv.status}")
        inv.last_reminder_on = ctx.today
    msg = OutboundMessage(
        tenant_id=ctx.tenant_id,
        to_address=cust.email,
        subject=inp.subject,
        body=inp.body,
        doc_type="customer",
        doc_id=str(cust.id),
        created_by=ctx.actor.key,
    )
    ctx.session.add(msg)
    ctx.session.flush()
    return {"id": str(msg.id), "number": cust.code, "status": "queued", "to": cust.email}


__all__ = ["exposure"]
_ = date  # keep import for type checkers
