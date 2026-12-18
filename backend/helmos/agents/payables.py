"""Payables agents: the payables watch and bill intake.

Helmos records payments; it never moves money. The payables watch proposes a payment run for
bills falling due, and a person with the finance head's approval makes the transfer from the
bank and records it. Bill intake reads a supplier's bill email, finds the supplier and our
purchase order, and drafts the bill at the order's rates. It never changes where a supplier is
paid: a request in an email to pay a new account is flagged as a likely fraud attempt.
"""

from __future__ import annotations

import datetime as dt
import re
import uuid
from decimal import Decimal, InvalidOperation
from typing import Any, ClassVar

from sqlalchemy import select

from ..kernel.models import InboxItem
from ..kernel.money import inr
from ..kernel.text import count
from ..modules.o2c.gst import valid_gstin
from ..modules.p2p import queries as BQ
from ..modules.p2p import service as ps
from ..modules.p2p.models import PurchaseBill, PurchaseOrder, PurchaseOrderLine, Supplier
from .base import AgentCtx, Flag, Plan, Proposal, register

Z = Decimal("0")
_GSTIN = re.compile(r"\b(\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z])\b")
_INVOICE = re.compile(
    r"\b(?:invoice|inv|bill)\s*(?:no\.?|number|num|#)?\s*[:#.\-]?\s*([A-Za-z0-9][A-Za-z0-9/\-]{0,15})", re.I
)
_TOTAL = re.compile(
    r"\b(?:grand\s+total|total\s+amount|invoice\s+total|amount\s+payable|total)\b[^0-9\n]{0,20}?([0-9][0-9,]*(?:\.\d{1,2})?)",
    re.I,
)
_DMY = re.compile(r"\b(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})\b")
_MONTHS = {
    m: i
    for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)
}
_DMONY = re.compile(r"\b(\d{1,2})\s*(?:st|nd|rd|th)?\s+([A-Za-z]{3,9})\.?,?\s+(\d{4})\b")
_MONDY = re.compile(r"\b([A-Za-z]{3,9})\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})\b")
_BANK_WORDS = re.compile(r"\b(bank|account|a/c|ifsc)\b", re.I)
_CHANGE_WORDS = re.compile(r"\b(new|changed?|updated?|revised|different|switch(?:ed)?)\b", re.I)


def _open_keys(actx: AgentCtx, name: str) -> set[str]:
    return set(
        actx.ctx.session.execute(
            select(InboxItem.doc_id).where(
                InboxItem.status == "open", InboxItem.source == name, InboxItem.doc_id.is_not(None)
            )
        ).scalars()
    )


def _proposed_bills(actx: AgentCtx, name: str) -> set[str]:
    """Bills already in an open payment-run proposal from this agent."""
    out: set[str] = set()
    for payload in actx.ctx.session.execute(
        select(InboxItem.payload).where(
            InboxItem.status == "open", InboxItem.source == name, InboxItem.command == "p2p.pay_bills"
        )
    ).scalars():
        out |= set(payload.get("bill_ids", []))
    return out


class PayablesWatch:
    """Each morning: proposes a payment run for bills due soon, and flags TDS falling due, MSME bills near their legal limit, goods received but never
    billed, late purchase orders and recent changes to supplier bank details."""

    name: ClassVar[str] = "payables_watch"
    reads_untrusted: ClassVar[bool] = False

    def plan(self, actx: AgentCtx) -> Plan:
        ctx = actx.ctx
        plan = Plan()
        if not ctx.config.purchasing.enabled:
            plan.summary = "purchasing is off for this company"
            return plan
        today = ctx.today
        pay_within = int(actx.setting("pay_within_days", 3))
        msme_warn = int(actx.setting("msme_warn_days", 7))
        unbilled_after = int(actx.setting("unbilled_after_days", 30))
        tds_warn = int(actx.setting("tds_warn_days", 3))
        seen = _open_keys(actx, self.name)
        proposed = _proposed_bills(actx, self.name)

        bills = list(
            ctx.session.execute(
                select(PurchaseBill)
                .where(PurchaseBill.status.in_(ps.OPEN_BILL))
                .order_by(PurchaseBill.due_date, PurchaseBill.number)
            ).scalars()
        )
        sups = {s.id: s for s in ctx.session.execute(select(Supplier)).scalars()}

        # ---- payment run
        run, no_bank, held = [], [], []
        for b in bills:
            if b.due_date > today + dt.timedelta(days=pay_within) or str(b.id) in proposed:
                continue
            s = sups[b.supplier_id]
            if not s.bank_account:
                no_bank.append(b)
            elif ps.recently_changed(ctx, s):
                held.append(b)
            else:
                run.append(b)
        if run:
            total = sum((b.outstanding for b in run), Z)
            names = sorted({sups[b.supplier_id].name for b in run})
            late = [b for b in run if b.due_date < today]
            plan.proposals.append(
                Proposal(
                    "p2p.pay_bills",
                    {"bill_ids": [str(b.id) for b in run], "mode": "neft"},
                    confidence=0.9,
                    reason=(
                        f"{len(run)} bill{'s' if len(run) != 1 else ''} due by "
                        f"{(today + dt.timedelta(days=pay_within)).isoformat()}"
                        + (f", {len(late)} already past due" if late else "")
                        + f": {', '.join(names[:4])}{' and others' if len(names) > 4 else ''}. "
                        "Make the transfers from the bank, then approve this to record them."
                    ),
                    title=f"Pay {len(run)} supplier bill{'s' if len(run) != 1 else ''} ({inr(total)})",
                    evidence={
                        "bills": [
                            {
                                "number": b.number,
                                "supplier": sups[b.supplier_id].name,
                                "invoice": b.supplier_invoice_no,
                                "due": b.due_date.isoformat(),
                                "amount": b.outstanding,
                                "paid_to": ps.paid_to(sups[b.supplier_id]),
                                "msme": sups[b.supplier_id].msme,
                            }
                            for b in run
                        ],
                        "total": total,
                    },
                )
            )
        for b in no_bank:
            key = f"nobank:{b.supplier_id}"
            if key in seen:
                continue
            s = sups[b.supplier_id]
            seen.add(key)
            plan.flags.append(
                Flag(
                    f"{s.name} has bills due but no bank account on record",
                    f"Bill {b.number} ({inr(b.outstanding)}) is due on {b.due_date.isoformat()}. Get the account "
                    "details from the supplier on their letterhead and confirm them by phone on a number you "
                    "already had, then add them; a finance head approves every bank change.",
                    0.95,
                    {"supplier": s.code, "bill": b.number, "amount": b.outstanding},
                    "supplier",
                    key,
                )
            )
        for b in held:
            key = f"bankhold:{b.id}"
            if key in seen:
                continue
            s = sups[b.supplier_id]
            seen.add(key)
            plan.flags.append(
                Flag(
                    f"Hold {s.name}'s payment until the new bank account is confirmed",
                    f"{s.name}'s bank details changed {ps.bank_changed_days(ctx, s)} days ago. Bill {b.number} "
                    f"({inr(b.outstanding)}) is due on {b.due_date.isoformat()}. Changed bank details are the "
                    "usual way invoice fraud works, so call the supplier on a number you already had before "
                    "paying the new account.",
                    0.95,
                    {"supplier": s.code, "bill": b.number, "paid_to": ps.paid_to(s)},
                    "purchase_bill",
                    key,
                )
            )

        # ---- MSME limit (45 days under the MSMED Act and section 43B(h))
        for b in bills:
            s = sups[b.supplier_id]
            left = (b.due_date - today).days
            if not s.msme or left > msme_warn:
                continue
            key = f"msme:{b.id}"
            if key in seen:
                continue
            seen.add(key)
            past = left < 0
            plan.flags.append(
                Flag(
                    f"{s.name} is an MSME: bill {b.supplier_invoice_no} "
                    + ("is past the legal limit" if past else f"must be paid in {left} days"),
                    f"Bill {b.number} ({inr(b.outstanding)}) {'was' if past else 'is'} due by "
                    f"{b.due_date.isoformat()}. MSME suppliers are owed interest after the limit, and the "
                    "unpaid amount cannot be claimed as an expense this year until it is paid.",
                    1.0 if past else 0.95,
                    {"supplier": s.code, "bill": b.number, "due": b.due_date.isoformat(), "days_left": left},
                    "purchase_bill",
                    key,
                )
            )

        # ---- goods received, never billed
        for r in BQ.received_not_billed(ctx, older_than_days=unbilled_after):
            key = f"unbilled:{r['po_line_id']}"
            if key in seen:
                continue
            seen.add(key)
            s = sups.get(uuid.UUID(r["supplier_id"]))
            plan.flags.append(
                Flag(
                    f"No bill yet for goods received on {r['po']}",
                    f"{r['qty']:g} of {r['description']} from {s.name if s else 'a supplier'} arrived "
                    f"{r['days']} days ago ({inr(r['value'])}) and no bill covers it. Ask the supplier for the "
                    "invoice: until it is booked the GST credit cannot be claimed.",
                    0.85,
                    {"order": r["po"], "qty": r["qty"], "value": r["value"], "days": r["days"]},
                    "purchase_order",
                    key,
                )
            )

        # ---- late purchase orders
        for po in ctx.session.execute(
            select(PurchaseOrder).where(
                PurchaseOrder.status.in_(("open", "partly_received")),
                PurchaseOrder.expected_date.is_not(None),
                PurchaseOrder.expected_date < today,
            )
        ).scalars():
            key = f"late:{po.id}"
            if key in seen:
                continue
            seen.add(key)
            s = sups[po.supplier_id]
            assert po.expected_date is not None
            plan.flags.append(
                Flag(
                    f"{po.number} from {s.name} is {(today - po.expected_date).days} days late",
                    f"It was expected on {po.expected_date.isoformat()} and "
                    + ("part of it has arrived." if po.status == "partly_received" else "nothing has arrived.")
                    + " Chase the supplier or close the order.",
                    0.8,
                    {"order": po.number, "expected": po.expected_date.isoformat()},
                    "purchase_order",
                    key,
                )
            )

        # ---- duplicate bills under different numbers
        by_amount: dict[tuple[uuid.UUID, Decimal], list[PurchaseBill]] = {}
        for b in bills:
            by_amount.setdefault((b.supplier_id, b.grand_total), []).append(b)
        for (sid, amount), group in by_amount.items():
            group = [g for g in group if abs((g.supplier_invoice_date - group[0].supplier_invoice_date).days) <= 7]
            if len(group) < 2:
                continue
            key = "dup:" + ":".join(sorted(str(g.id)[:8] for g in group))[:58]
            if key in seen:
                continue
            seen.add(key)
            plan.flags.append(
                Flag(
                    f"{sups[sid].name} may have billed twice",
                    f"Bills {', '.join(g.supplier_invoice_no for g in group)} are each for {inr(amount)} and dated "
                    "within a week of each other. Check they are for different deliveries before paying both.",
                    0.75,
                    {"bills": [g.number for g in group], "amount": amount},
                    "supplier",
                    key,
                )
            )

        # ---- TDS due
        tds = BQ.tds(ctx)
        for m in tds["months"]:
            if m["unpaid"] <= 0 or (m["due"] - today).days > tds_warn:
                continue
            key = f"tds:{m['period']}"
            if key in seen:
                continue
            seen.add(key)
            plan.flags.append(
                Flag(
                    f"Pay {inr(m['unpaid'])} TDS for {m['period']} by {m['due'].isoformat()}",
                    f"TDS deducted from supplier bills in {m['period']} is due to the government by "
                    f"{m['due'].isoformat()}"
                    + (" and is already late; interest runs from the deduction date." if m["late"] else ".")
                    + " Pay it through the bank, then record the challan number on the TDS page.",
                    1.0 if m["late"] else 0.95,
                    {"period": m["period"], "by_section": m["by_section"], "due": m["due"].isoformat()},
                    "tds",
                    key,
                )
            )
        plan.summary = f"{count(len(plan.proposals), 'proposal')}, {count(len(plan.flags), 'flag')}" + (
            f", {count(len(run), 'bill')} in the payment run" if run else ""
        )
        return plan


# ------------------------------------------------------------------ bill intake


def _read_invoice_no(text: str) -> str | None:
    for m in _INVOICE.finditer(text):
        v = m.group(1).strip("-/.")
        if any(c.isdigit() for c in v) and v.lower() not in ("no", "number"):
            return v[:16]
    return None


def _read_date(text: str, today: dt.date) -> dt.date | None:
    found: list[dt.date] = []
    for m in _DMY.finditer(text):
        try:
            found.append(dt.date(int(m.group(3)), int(m.group(2)), int(m.group(1))))
        except ValueError:
            continue
    for m in _DMONY.finditer(text):
        mon = _MONTHS.get(m.group(2)[:3].lower())
        if mon:
            try:
                found.append(dt.date(int(m.group(3)), mon, int(m.group(1))))
            except ValueError:
                continue
    for m in _MONDY.finditer(text):
        mon = _MONTHS.get(m.group(1)[:3].lower())
        if mon:
            try:
                found.append(dt.date(int(m.group(3)), mon, int(m.group(2))))
            except ValueError:
                continue
    past = [d for d in found if today - dt.timedelta(days=365) <= d <= today]
    return past[0] if past else None


def _read_total(text: str) -> Decimal | None:
    best = None
    for m in _TOTAL.finditer(text):
        try:
            v = Decimal(m.group(1).replace(",", ""))
        except InvalidOperation:
            continue
        if v > 0:
            best = v  # the last "total" in a bill is usually the grand total
    return best


def _match_supplier(ctx: Any, text: str, sender: str | None) -> tuple[Supplier | None, str, str | None]:
    sups = list(ctx.session.execute(select(Supplier).where(Supplier.is_active.is_(True))).scalars())
    gstins = [g for g in _GSTIN.findall(text.upper()) if valid_gstin(g)]
    ours = ctx.config.company.gstin
    theirs = [g for g in gstins if g != ours]
    for g in theirs:
        hit = next((s for s in sups if s.gstin == g), None)
        if hit:
            return hit, "GSTIN on the bill", g
    if sender and "@" in sender:
        addr = sender.strip().lower()
        hit = next((s for s in sups if s.email and s.email.lower() == addr), None)
        if hit:
            return hit, "sender email", theirs[0] if theirs else None
        domain = addr.split("@", 1)[1]
        same = [s for s in sups if s.email and s.email.lower().split("@")[-1] == domain]
        if len(same) == 1:
            return same[0], "sender domain", theirs[0] if theirs else None
    low = text.lower()
    named = [s for s in sups if any(n and n.lower() in low for n in [s.name, *s.aliases])]
    if len(named) == 1:
        return named[0], "name in the email", theirs[0] if theirs else None
    return None, "", theirs[0] if theirs else None


class BillIntake:
    """Reads a supplier's bill email, matches it to the supplier and our purchase order, and
    drafts the bill for what was received at the order's rates. The draft goes through the
    three-way match like any other; the supplier's stated total is checked against the lines."""

    name: ClassVar[str] = "bill_intake"
    reads_untrusted: ClassVar[bool] = True

    def plan(self, actx: AgentCtx) -> Plan:
        ctx, t = actx.ctx, actx.trigger
        plan = Plan()
        if not ctx.config.purchasing.enabled:
            plan.summary = "purchasing is off for this company"
            return plan
        text = f"{t.subject or ''}\n{t.text or ''}"
        ev: dict[str, Any] = {"email": {"from": t.sender, "subject": t.subject, "excerpt": actx.masked_text[:1500]}}
        s, via, gstin = _match_supplier(ctx, text, t.sender)

        if _BANK_WORDS.search(text) and _CHANGE_WORDS.search(text):
            plan.flags.append(
                Flag(
                    f"Bill email from {t.sender or 'a sender'} mentions new bank details",
                    "This email talks about a new or changed bank account. Helmos never changes where a "
                    "supplier is paid from an email. Call the supplier on a number you already had before "
                    "changing anything; changed bank details are the most common invoice fraud.",
                    1.0,
                    ev,
                    "supplier" if s else None,
                    f"bankmail:{s.id}" if s else None,
                )
            )

        if s is None:
            plan.flags.append(
                Flag(
                    f"Couldn't tell which supplier sent a bill from {t.sender or 'an email'}",
                    "No supplier matched the GSTIN, sender or name in this email. A person should look at it.",
                    0.0,
                    ev | {"gstin_on_bill": gstin},
                )
            )
            plan.summary = "no supplier matched"
            return plan
        ev["supplier"] = {"code": s.code, "name": s.name, "via": via}
        if gstin and s.gstin and gstin != s.gstin:
            plan.flags.append(
                Flag(
                    f"GSTIN on {s.name}'s bill differs from the supplier master",
                    f"The bill shows {gstin}; the master has {s.gstin}. The GST credit is claimed against the "
                    "GSTIN on the invoice, so check which is right before booking it.",
                    0.95,
                    ev,
                    "supplier",
                    f"gstin:{s.id}:{gstin}",
                )
            )
            plan.summary = "GSTIN mismatch"
            return plan

        invoice_no = _read_invoice_no(text)
        invoice_date = _read_date(text, ctx.today)
        stated = _read_total(text)
        ev |= {"invoice_no": invoice_no, "invoice_date": invoice_date, "stated_total": stated}

        orders = list(
            ctx.session.execute(
                select(PurchaseOrder)
                .where(
                    PurchaseOrder.supplier_id == s.id,
                    PurchaseOrder.status.in_(("open", "partly_received", "received")),
                )
                .order_by(PurchaseOrder.date)
            ).scalars()
        )
        upper = text.upper()
        po = next((p for p in orders if p.number.upper() in upper), None)
        if po is None:
            plan.flags.append(
                Flag(
                    f"Bill from {s.name} names none of our open purchase orders",
                    "Book it by hand against the right order, or as a bill without an order if it is for "
                    "services. Bills over the limit with no order wait for a finance head.",
                    0.5,
                    ev | {"open_orders": [p.number for p in orders]},
                    "supplier",
                    f"noorder:{s.id}:{invoice_no or ''}"[:63],
                )
            )
            plan.summary = "no purchase order found"
            return plan
        ev["order"] = po.number
        if invoice_no is None or invoice_date is None:
            missing = " and ".join(
                w for w, v in (("invoice number", invoice_no), ("invoice date", invoice_date)) if v is None
            )
            plan.flags.append(
                Flag(
                    f"Couldn't read the {missing} on {s.name}'s bill for {po.number}",
                    "Book it by hand from the attached invoice.",
                    0.4,
                    ev,
                    "purchase_order",
                    f"unread:{po.id}:{invoice_no or ''}"[:63],
                )
            )
            plan.summary = f"missing {missing}"
            return plan

        stocked = ctx.config.inventory.enabled
        lines = []
        for pl in ctx.session.execute(
            select(PurchaseOrderLine).where(PurchaseOrderLine.po_id == po.id).order_by(PurchaseOrderLine.line_no)
        ).scalars():
            from ..modules.o2c.models import Item

            it = ctx.session.get(Item, pl.item_id)
            have = pl.received_qty if (stocked and it is not None and it.is_stock_item) else pl.qty
            left = have - pl.billed_qty
            if left > 0:
                lines.append({"po_line_id": str(pl.id), "qty": str(left), "rate": str(pl.rate)})
        if not lines:
            plan.flags.append(
                Flag(
                    f"{s.name} billed {po.number}, but nothing is waiting to be billed",
                    "Everything received on this order is already billed. This may be a duplicate bill.",
                    0.8,
                    ev,
                    "purchase_order",
                    f"nothing:{po.id}:{invoice_no}"[:63],
                )
            )
            plan.summary = "nothing to bill"
            return plan
        payload: dict[str, Any] = {
            "supplier_id": str(s.id),
            "po_id": str(po.id),
            "supplier_invoice_no": invoice_no,
            "supplier_invoice_date": invoice_date.isoformat(),
            "source": "email",
            "notes": f"Drafted from {t.sender or 'an email'}: {t.subject or ''}"[:500],
            "lines": lines,
        }
        if stated is not None:
            payload["stated_total"] = str(stated)
        confidence = 0.9 if via == "GSTIN on the bill" else 0.85
        plan.proposals = [
            Proposal(
                "p2p.create_bill",
                payload,
                confidence,
                f"{s.name} matched by {via}; bill {invoice_no} against {po.number}, "
                f"{count(len(lines), 'line')} at the order's rates",
                title=f"Draft bill {invoice_no} from {s.name}",
                evidence=ev,
            ),
            Proposal(
                "p2p.submit_bill",
                {"bill_id": "$ref:0.id"},
                confidence,
                f"Book bill {invoice_no} from {s.name} once checked",
                title=f"Book bill {invoice_no} from {s.name}",
                evidence=ev,
            ),
        ]
        plan.summary = f"bill {invoice_no} from {s.name} against {po.number}"
        return plan


register(PayablesWatch())
register(BillIntake())
