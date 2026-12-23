"""Where one order stands on its way from the customer's request to money in the bank.

The steps are read from the documents themselves, never stored, so they can't disagree with the
books. The result names the one thing to do next, in words a person who has never used an ERP
understands, and what the order has done to stock, GST and profit so far.
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select

from ...kernel.context import Ctx
from ...kernel.errors import HelmosError, NotFound
from ...kernel.models import InboxItem
from ...kernel.money import inr
from ..ledger.models import Account, JournalEntry, JournalLine
from .models import CreditNote, Customer, Delivery, Item, SalesInvoice, SalesOrder

ZERO = Decimal("0")
POSTED = ("unpaid", "partly_paid", "paid")

LABELS = {
    "received": "Order received",
    "confirmed": "Confirmed",
    "sent": "Goods sent",
    "invoiced": "Billed",
    "einvoice": "GST portal",
    "paid": "Money received",
}


def _qty(v: Decimal) -> str:
    return f"{v.normalize():f}"


def order_stage(status: str, owed: Decimal) -> str:
    """One word for the order list: what this order is waiting for."""
    if status == "draft":
        return "to_confirm"
    if status in ("open", "partly_delivered"):
        return "to_send"
    if status == "delivered":
        return "to_bill"
    if status == "completed":
        return "to_collect" if owed > 0 else "done"
    return status


def owed_by_order(ctx: Ctx, ids: list[uuid.UUID]) -> dict[uuid.UUID, Decimal]:
    """What customers still owe on each of these orders' invoices."""
    if not ids:
        return {}
    return {
        k: v
        for k, v in ctx.session.execute(
            select(SalesInvoice.sales_order_id, func.sum(SalesInvoice.outstanding))
            .where(SalesInvoice.sales_order_id.in_(ids), SalesInvoice.status.in_(POSTED))
            .group_by(SalesInvoice.sales_order_id)
        ).all()
        if k is not None
    }


def _waiting(ctx: Ctx, command: str, **payload: str) -> list[InboxItem]:
    """The open inbox items that would run this command on this document, newest first."""
    return list(
        ctx.session.execute(
            select(InboxItem)
            .where(InboxItem.status == "open", InboxItem.command == command, InboxItem.payload.contains(payload))
            .order_by(InboxItem.created_at.desc())
        ).scalars()
    )


def _receipt_waiting(ctx: Ctx, customer_id: uuid.UUID, invoices: list[SalesInvoice]) -> InboxItem | None:
    """A receipt waiting for approval that would settle one of these invoices, or one from the
    same customer that names no invoice."""
    ours = {str(i.id) for i in invoices}
    unnamed = None
    for item in _waiting(ctx, "o2c.record_payment", customer_id=str(customer_id)):
        named = {str(a.get("invoice_id")) for a in item.payload.get("allocations") or []}
        if named & ours:
            return item
        if not named and unnamed is None:
            unnamed = item
    return unnamed


def _short(ctx: Ctx, so: SalesOrder) -> list[dict[str, Any]]:
    """Lines the default warehouse can't fill today."""
    if not ctx.config.inventory.enabled:
        return []
    from ..inv import service as stock  # local: stock reads sales, not the other way round

    try:
        wh = stock.warehouse(ctx, None)
    except HelmosError:  # no default warehouse: the delivery form asks which one
        return []
    need: dict[uuid.UUID, Decimal] = {}
    for ln in so.lines:
        left = ln.qty - ln.delivered_qty
        if left > 0:
            need[ln.item_id] = need.get(ln.item_id, ZERO) + left
    out = []
    for item_id, qty in need.items():
        item = ctx.session.get(Item, item_id)
        if item is None or not item.is_stock_item:
            continue
        have = stock.available(ctx, item, wh)
        if have < qty:
            out.append({"item": item.name, "sku": item.sku, "need": qty, "have": have, "warehouse": wh.name})
    return out


def _effect(ctx: Ctx, ids: list[str]) -> dict[str, Decimal]:
    """What these documents posted to income, costs and GST, straight from the ledger."""
    mapping = ctx.config.coa.mapping
    gst_codes = {mapping[k] for k in ("cgst_out", "sgst_out", "igst_out") if k in mapping}
    out = {"sales": ZERO, "cost": ZERO, "gst": ZERO}
    if not ids:
        return out
    for code, kind, debit, credit in ctx.session.execute(
        select(JournalLine.account_code, Account.type, func.sum(JournalLine.debit), func.sum(JournalLine.credit))
        .join(JournalEntry, JournalEntry.id == JournalLine.entry_id)
        .join(Account, Account.code == JournalLine.account_code)
        .where(JournalEntry.source_id.in_(ids), JournalEntry.source_type != "payment")
        .group_by(JournalLine.account_code, Account.type)
    ).all():
        if code in gst_codes:
            out["gst"] += credit - debit
        elif kind == "income":
            out["sales"] += credit - debit
        elif kind == "expense":
            out["cost"] += debit - credit
    return out


def _einvoice(ctx: Ctx, cust: Customer, invoices: list[SalesInvoice]) -> dict[str, Any]:
    """Whether each invoice has its number from the government portal, and if it needs one."""
    from ..gst import service as gst

    if not gst.einvoice_on(ctx):
        return {"state": "skipped", "detail": "Not needed: e-invoicing is off for this company"}
    if not cust.gstin:
        return {"state": "skipped", "detail": "Not needed: the customer has no GST number"}
    sandbox = ctx.config.gst.einvoice.mode == "sandbox"
    for inv in invoices:
        e = gst.einvoice_of(ctx, inv.id)
        if e is not None and e.status in ("generated", "cancelled"):
            continue
        by = gst.report_by(ctx, inv.date)
        if by is not None and ctx.today > by:
            return {"state": "skipped", "detail": f"Missed: it was due on the portal by {by:%d %b %Y}"}
        _, errors = gst.build_for(ctx, inv)
        return {"state": "todo", "invoice": inv, "report_by": by, "errors": errors, "sandbox": sandbox}
    return {"state": "done", "detail": "Practice number from the test portal" if sandbox else "Number received"}


def journey(ctx: Ctx, kind: str, ident: uuid.UUID) -> dict[str, Any]:
    s = ctx.session
    so: SalesOrder | None = None
    if kind == "sales_orders":
        so = s.get(SalesOrder, ident)
        if so is None:
            raise NotFound("sales order not found")
    else:
        inv = s.get(SalesInvoice, ident)
        if inv is None:
            raise NotFound("invoice not found")
        if inv.against_invoice_id:
            inv = s.get(SalesInvoice, inv.against_invoice_id) or inv
        so = s.get(SalesOrder, inv.sales_order_id) if inv.sales_order_id else None

    if so is not None:
        q = select(SalesInvoice).where(SalesInvoice.sales_order_id == so.id, SalesInvoice.status != "cancelled")
        invoices = list(s.execute(q.order_by(SalesInvoice.date, SalesInvoice.created_at)).scalars())
        deliveries = list(
            s.execute(
                select(Delivery)
                .where(Delivery.sales_order_id == so.id, Delivery.status == "submitted")
                .order_by(Delivery.date)
            ).scalars()
        )
        customer_id = so.customer_id
    else:
        invoices = [inv] if inv.status != "cancelled" else []
        deliveries = []
        customer_id = inv.customer_id
    cust = s.get(Customer, customer_id)
    assert cust is not None
    drafts = [i for i in invoices if i.status == "draft"]
    posted = [i for i in invoices if i.status in POSTED]
    extra = (
        list(
            s.execute(select(SalesInvoice).where(SalesInvoice.against_invoice_id.in_([i.id for i in posted]))).scalars()
        )
        if posted
        else []
    )
    notes = (
        list(s.execute(select(CreditNote).where(CreditNote.invoice_id.in_([i.id for i in posted]))).scalars())
        if posted
        else []
    )
    billed = sum((i.grand_total for i in posted), ZERO)
    owed = sum((i.outstanding for i in posted), ZERO)
    effect = _effect(ctx, [str(d.id) for d in (*deliveries, *posted, *extra, *notes)])
    cancelled = (so is not None and so.status == "cancelled") or (so is None and not invoices)

    steps: list[dict[str, Any]] = []
    nxt: dict[str, Any] | None = None

    def step(key: str, state: str, detail: str = "", **doc: Any) -> None:
        steps.append({"key": key, "label": LABELS[key], "state": state, "detail": detail, **doc})

    def ask(key: str, action: str, title: str, why: str, **ids: Any) -> None:
        """The one thing to do now. Only the first unfinished step gets to ask."""
        nonlocal nxt
        if nxt is None:
            nxt = {"step": key, "action": action, "title": title, "why": why, **ids}
            steps[-1]["state"] = "now"

    if so is not None:
        by_mail = so.source == "email"
        step("received", "done", f"By email from {cust.name}" if by_mail else f"From {cust.name}", on=so.date)

        if so.status == "draft":
            step("confirmed", "todo", "Nobody has agreed to it yet")
            item = next(iter(_waiting(ctx, "o2c.submit_sales_order", sales_order_id=str(so.id))), None)
            if item is not None:
                ask(
                    "confirmed",
                    "approve",
                    "Check the order and approve it",
                    "Helmos read the email and prepared this order. It waits in your Inbox until a person agrees.",
                    inbox_item_id=str(item.id),
                )
            else:
                ask(
                    "confirmed",
                    "confirm",
                    "Confirm the order",
                    "Until you confirm, nothing is promised to the customer and nothing can be sent.",
                )
        else:
            step("confirmed", "done", "Agreed with the customer")

        total = sum((ln.qty for ln in so.lines), ZERO)
        sent = sum((ln.delivered_qty for ln in so.lines), ZERO)
        ordered = sum((ln.invoiced_qty for ln in so.lines), ZERO)
        if so.status != "draft" and sent >= total:
            step("sent", "done", f"{_qty(sent)} left the warehouse", on=deliveries[-1].date if deliveries else None)
        elif so.status == "completed":
            step("sent", "skipped", "Nothing to send")
        else:
            step("sent", "todo", f"{_qty(sent)} of {_qty(total)} sent" if sent else "Still in the warehouse")
            short = _short(ctx, so) if so.status != "draft" else []
            # Part of it is out and the rest isn't in stock: bill what went before waiting for more.
            if so.status != "draft" and not (short and sent > ordered):
                why = "The goods leave your stock, and what they cost you is counted as spent."
                if short:
                    x = short[0]
                    why = (
                        f"{x['warehouse']} has {_qty(x['have'])} {x['item']} and this order needs {_qty(x['need'])}. "
                        "Send what you have, or bring in more first."
                    )
                ask("sent", "deliver", "Send the goods", why, short=short)

        if posted and ordered >= total and not drafts:
            step("invoiced", "done", ", ".join(i.number for i in posted), on=posted[-1].date)
        else:
            step("invoiced", "todo", f"{inr(billed)} billed so far" if billed else "")
    elif invoices:
        done = bool(posted) and not drafts
        step("invoiced", "done" if done else "todo", ", ".join(i.number for i in posted))

    if steps and steps[-1]["state"] != "done":
        if drafts:
            ask(
                "invoiced",
                "post_invoice",
                "Finish the invoice",
                "It is still a draft. Finishing it gives it a number and counts the sale.",
                invoice_id=str(drafts[0].id),
            )
        elif so is not None:
            ask(
                "invoiced",
                "invoice",
                "Make the GST invoice",
                "This is the bill the customer pays. The sale and its GST are counted from here.",
            )

    ei = _einvoice(ctx, cust, posted) if posted else {"state": "todo"}
    step("einvoice", ei["state"], ei.get("detail", ""))
    if posted and ei["state"] == "todo":
        first: SalesInvoice = ei["invoice"]
        if ei["errors"]:
            ask(
                "einvoice",
                "fix_einvoice",
                "Fix the invoice for the GST portal",
                " ".join(f"{e.rstrip('.')}." for e in ei["errors"]),
                invoice_id=str(first.id),
                report_by=ei["report_by"],
            )
        else:
            why = "The government's portal gives each business invoice a number, called an IRN."
            if ei["sandbox"]:
                why += " Helmos uses a test portal for now, so this number is only for practice."
            ask(
                "einvoice",
                "einvoice",
                "Get the e-invoice number",
                why,
                invoice_id=str(first.id),
                number=first.number,
                report_by=ei["report_by"],
                sandbox=ei["sandbox"],
            )

    if posted and owed <= 0 and not drafts:
        step("paid", "done", f"{inr(billed)} settled")
    else:
        step("paid", "todo", f"{inr(owed)} still to come" if posted else "")
        if posted:
            unpaid = next((i for i in posted if i.outstanding > 0), posted[0])
            item = _receipt_waiting(ctx, cust.id, posted)
            if item is not None:
                ask(
                    "paid",
                    "approve_payment",
                    "Check the money received",
                    f"Helmos found {inr(item.amount or ZERO)} from {cust.name} in your bank statement. "
                    "Approve it to settle the invoice.",
                    inbox_item_id=str(item.id),
                )
            else:
                ask(
                    "paid",
                    "collect",
                    f"Wait for {inr(owed)}",
                    f"{cust.name} has until {unpaid.due_date:%d %b} to pay. When the money comes, upload your bank "
                    "statement and Helmos finds it, or enter it yourself.",
                    invoice_id=str(unpaid.id),
                    due_date=unpaid.due_date,
                    overdue=unpaid.due_date < ctx.today,
                )

    return {
        "order": {"id": str(so.id), "number": so.number, "status": so.status} if so is not None else None,
        "customer": {"id": str(cust.id), "name": cust.name},
        "cancelled": cancelled,
        "steps": [] if cancelled else steps,
        "next": None if cancelled else nxt,
        "finished": not cancelled and bool(posted) and nxt is None,
        "invoices": [
            {
                "id": str(i.id),
                "number": i.number,
                "status": i.status,
                "date": i.date,
                "grand_total": i.grand_total,
                "outstanding": i.outstanding,
            }
            for i in invoices
        ],
        "money": {
            "goods_cost": effect["cost"],
            "sales": effect["sales"],
            "gst": effect["gst"],
            "billed": billed,
            "received": billed - owed,
            "owed": owed,
            "profit": effect["sales"] - effect["cost"],
            # Goods are out and not billed yet, so their cost shows as a loss until the invoice.
            "cost_before_sale": effect["cost"] > 0 and effect["sales"] == 0,
        },
    }
