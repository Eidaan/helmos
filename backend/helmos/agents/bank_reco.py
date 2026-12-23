"""Bank reco: works through imported bank statements each morning.

It proposes matching bank lines to book entries on statements that still have open lines
(matching posts nothing, it only links a bank line to the entry that is already in the
books). For a deposit on the main bank account that has no book entry yet, it proposes
recording a receipt when the narration names exactly one customer; a person approves each
one. It flags lines left open too long, statements whose running balance breaks, and
statements that don't reconcile.

Narrations are written by whoever sent or took the money, so they are matched against
customer names and nothing else: no word in them is ever read as an instruction.
"""

from __future__ import annotations

import re
from datetime import timedelta
from decimal import Decimal
from typing import Any, ClassVar

from sqlalchemy import func, select

from ..kernel.context import Ctx
from ..kernel.models import InboxItem
from ..kernel.money import inr
from ..kernel.text import count
from ..modules.conn import service as cs
from ..modules.conn.models import BankLine, BankStatement
from ..modules.o2c.models import Customer, SalesInvoice
from . import memory
from .base import AgentCtx, Flag, Plan, Proposal, register

Z = Decimal("0")
UNPAID = ("unpaid", "partly_paid")


def _open_keys(actx: AgentCtx, name: str) -> set[str]:
    return set(
        actx.ctx.session.execute(
            select(InboxItem.doc_id).where(
                InboxItem.status == "open", InboxItem.source == name, InboxItem.doc_id.is_not(None)
            )
        ).scalars()
    )


def _pending_receipts(actx: AgentCtx) -> set[str]:
    """Bank lines that already have a receipt waiting in the inbox."""
    rows = actx.ctx.session.execute(
        select(InboxItem.evidence).where(
            InboxItem.status == "open", InboxItem.command == "o2c.record_payment", InboxItem.source == "bank_reco"
        )
    ).scalars()
    return {str((e or {}).get("bank_line")) for e in rows}


def customer_named(customers: list[Customer], narration: str) -> Customer | None:
    """The one customer whose name or alias appears as whole words in the narration."""
    text = f" {memory.normalise(narration)} "
    hits = set()
    for c in customers:
        for name in [c.name, *c.aliases]:
            n = memory.normalise(name)
            # very short names ("AB") match too much of a bank narration
            if len(n) >= 4 and re.search(rf"\b{re.escape(n)}\b", text):
                hits.add(c.id)
    if len(hits) != 1:
        return None
    (cid,) = hits
    return next(c for c in customers if c.id == cid)


def invoice_paid(ctx: Ctx, c: Customer, ln: BankLine) -> tuple[SalesInvoice | None, bool]:
    """The invoice a deposit pays, and whether the bank line names it. A number written in the
    narration wins, then an invoice that owes exactly this much, the oldest first."""
    unpaid = list(
        ctx.session.execute(
            select(SalesInvoice)
            .where(SalesInvoice.customer_id == c.id, SalesInvoice.status.in_(UNPAID))
            .order_by(SalesInvoice.due_date, SalesInvoice.number)
        ).scalars()
    )
    named = cs.named_in(ln, unpaid)
    if named is not None:
        return named, True
    return next((i for i in unpaid if i.outstanding == ln.money_in), None), False


class BankReco:
    name: ClassVar[str] = "bank_reco"
    reads_untrusted: ClassVar[bool] = False

    def plan(self, actx: AgentCtx) -> Plan:
        ctx = actx.ctx
        plan = Plan()
        today = ctx.today
        stale_days = int(actx.setting("stale_days", 7))
        seen = _open_keys(actx, self.name)
        pending = _pending_receipts(actx)
        main_bank = ctx.config.coa.mapping.get("bank")
        open_count = dict(
            ctx.session.execute(
                select(BankLine.statement_id, func.count())
                .where(BankLine.status == "open")
                .group_by(BankLine.statement_id)
            ).all()
        )
        statements = list(
            ctx.session.execute(
                select(BankStatement)
                .where(BankStatement.to_date >= today - timedelta(days=120))
                .order_by(BankStatement.to_date, BankStatement.created_at)
            ).scalars()
        )
        customers = list(ctx.session.execute(select(Customer).where(Customer.is_active.is_(True))).scalars())
        n_matchable = n_receipts = 0

        for st in statements:
            label = f"{st.account_code} statement to {st.to_date:%d %b %Y}"
            if st.balance_breaks:
                key = f"breaks:{st.id}"
                if key not in seen:
                    plan.flags.append(
                        Flag(
                            f"The {label} has {count(st.balance_breaks, 'balance break')}",
                            "The running balance on the file doesn't follow from the lines, so some lines are "
                            "missing or doubled. Get the statement again from the bank before relying on it.",
                            0.95,
                            {"statement": str(st.id), "breaks": st.balance_breaks},
                            "bank_statement",
                            key,
                        )
                    )
            if not open_count.get(st.id):
                continue

            open_lines = [ln for ln in st.lines if ln.status == "open"]
            matchable = []
            for ln in open_lines:
                if cs.clear_match(ctx, ln) is not None:
                    matchable.append(ln)
            if matchable:
                n_matchable += len(matchable)
                plan.proposals.append(
                    Proposal(
                        "conn.auto_match_bank",
                        {"statement_id": str(st.id)},
                        confidence=0.9,
                        reason=f"{count(len(matchable), 'open line')} on the {label} each have exactly one book entry "
                        "with the same amount on the same side within the date window.",
                        title=f"Match {count(len(matchable), 'bank line')} on the {label}",
                        evidence={"statement": str(st.id), "lines": len(matchable)},
                    )
                )

            # deposits with no book entry yet
            taken = {ln.id for ln in matchable}
            if st.account_code == main_bank:
                for ln in open_lines:
                    if ln.id in taken or not ln.money_in or str(ln.id) in pending:
                        continue
                    cands = cs.candidates(ctx, ln)
                    lookalikes = cs.for_another_invoice(ctx, ln, cands)
                    if len(cands) > len(lookalikes):
                        continue  # a book entry exists, a person picks which
                    c = customer_named(customers, f"{ln.narration} {ln.reference}")
                    if c is None:
                        continue
                    owed = ctx.session.execute(
                        select(func.coalesce(func.sum(SalesInvoice.outstanding), Z)).where(
                            SalesInvoice.customer_id == c.id, SalesInvoice.status.in_(UNPAID)
                        )
                    ).scalar_one()
                    if owed <= 0:
                        continue
                    invoice, named = invoice_paid(ctx, c, ln)
                    fits = (invoice is not None or ln.money_in == owed) and not lookalikes
                    n_receipts += 1
                    taken.add(ln.id)
                    receipt: dict[str, Any] = {
                        "customer_id": str(c.id),
                        "amount": str(ln.money_in),
                        "date": ln.date.isoformat(),
                        "mode": "bank",
                        "reference": (ln.reference or ln.narration)[:80],
                        "bank_line_id": str(ln.id),
                    }
                    if invoice is not None:
                        # Without this the money would settle the customer's oldest invoice first.
                        paid = min(ln.money_in, invoice.outstanding)
                        receipt["allocations"] = [{"invoice_id": str(invoice.id), "amount": str(paid)}]
                    plan.proposals.append(
                        Proposal(
                            "o2c.record_payment",
                            receipt,
                            confidence=0.9 if fits else 0.8,
                            reason=(
                                f"{inr(ln.money_in)} came in on {ln.date:%d %b} with {c.name} in the narration. "
                                + (
                                    f"The bank line names invoice {invoice.number}."
                                    if invoice is not None and named
                                    else f"It equals what {invoice.number} still owes."
                                    if invoice is not None
                                    else f"It equals everything {c.name} owes."
                                    if ln.money_in == owed
                                    else f"{c.name} owes {inr(owed)} in all, so check which invoices it pays."
                                )
                                + (
                                    f" {lookalikes[0].number} already records the same amount against another "
                                    "invoice and has no bank line yet, so check that this is not the same money."
                                    if lookalikes
                                    else ""
                                )
                            ),
                            title=f"Record {inr(ln.money_in)} received from {c.name}",
                            evidence={"bank_line": str(ln.id), "narration": ln.narration[:200], "owed": owed},
                        )
                    )

            # lines this run matches or proposes a receipt for are being dealt with already
            stale = [ln for ln in open_lines if ln.id not in taken and (today - ln.date).days >= stale_days]
            if stale:
                key = f"stale:{st.id}:{len(stale)}"
                if key not in seen:
                    total = sum((ln.amount for ln in stale), Z)
                    plan.flags.append(
                        Flag(
                            f"{count(len(stale), 'bank line')} on the {label} are still unexplained",
                            f"They have been open {stale_days} days or more ({inr(total)} in all). Each one needs a "
                            "book entry, a match to an existing one, or a reason to ignore it.",
                            0.85,
                            {"statement": str(st.id), "lines": len(stale), "amount": total},
                            "bank_statement",
                            key,
                        )
                    )

        # the latest statement on each account should reconcile once nothing is open
        latest: dict[str, BankStatement] = {}
        for st in statements:
            latest[st.account_code] = st
        for st in latest.values():
            if open_count.get(st.id) or st.closing_balance is None:
                continue
            rec = cs.reconciliation(ctx, st)
            diff = rec["difference"]
            if diff:
                key = f"diff:{st.id}:{diff}"[:63]
                if key not in seen:
                    plan.flags.append(
                        Flag(
                            f"The {st.account_code} books are {inr(abs(diff))} off the bank on {st.to_date:%d %b}",
                            "Every bank line is matched or ignored, yet the bank balance and the books don't agree. "
                            "Look for book entries dated in the period that the bank never saw, or a wrong amount.",
                            0.9,
                            {"statement": str(st.id), "difference": diff},
                            "bank_statement",
                            key,
                        )
                    )

        plan.summary = (
            f"{count(len(statements), 'statement')} checked; {count(n_matchable, 'line')} ready to match, "
            f"{count(n_receipts, 'receipt')} proposed, {count(len(plan.flags), 'flag')}"
        )
        return plan


register(BankReco())
