"""Collections: finds overdue invoices and drafts a polite reminder per customer."""

from __future__ import annotations

from collections import defaultdict
from datetime import timedelta
from decimal import Decimal
from typing import ClassVar

from sqlalchemy import select

from ..kernel.money import inr
from ..kernel.text import count
from ..modules.o2c.commands import UNPAID
from ..modules.o2c.models import Customer, SalesInvoice
from .base import AgentCtx, Flag, Plan, Proposal, register


def _tone(days: int) -> tuple[str, str]:
    if days > 60:
        return (
            "Overdue invoices: please arrange payment",
            "These invoices are now more than two months past due. Please let us know today when we can "
            "expect payment, or if anything is holding it up.",
        )
    if days > 30:
        return (
            "Reminder: invoices past due",
            "A gentle reminder that the invoices below are past due. Could you let us know the expected payment date?",
        )
    return (
        "Friendly reminder: invoices due",
        "Just a quick reminder about the invoices below, which have "
        "passed their due date. If payment is already on its way, please ignore this note.",
    )


class Collections:
    name: ClassVar[str] = "collections"
    reads_untrusted: ClassVar[bool] = False

    def plan(self, actx: AgentCtx) -> Plan:
        ctx = actx.ctx
        after = int(actx.setting("overdue_after_days", 1))
        minimum = Decimal(str(actx.setting("min_outstanding", 1000)))
        cooldown = int(actx.setting("cooldown_days", 7))
        cutoff = ctx.today - timedelta(days=after)
        invs = ctx.session.execute(
            select(SalesInvoice)
            .where(SalesInvoice.status.in_(UNPAID), SalesInvoice.due_date <= cutoff)
            .order_by(SalesInvoice.due_date)
        ).scalars()
        per: dict[object, list[SalesInvoice]] = defaultdict(list)
        for inv in invs:
            if inv.last_reminder_on and (ctx.today - inv.last_reminder_on).days < cooldown:
                continue
            per[inv.customer_id].append(inv)
        plan = Plan(summary="")
        company = ctx.config.company.legal_name
        for cid, rows in per.items():
            total = sum((r.outstanding for r in rows), Decimal("0"))
            if total < minimum:
                continue
            cust = ctx.session.get(Customer, cid)
            if cust is None:
                continue
            oldest = max((ctx.today - r.due_date).days for r in rows)
            evidence = {
                "invoices": [
                    {
                        "number": r.number,
                        "due_date": r.due_date.isoformat(),
                        "days_overdue": (ctx.today - r.due_date).days,
                        "outstanding": str(r.outstanding),
                    }
                    for r in rows
                ],
                "total": str(total),
                "oldest_days": oldest,
            }
            if not cust.email:
                plan.flags.append(
                    Flag(
                        f"{cust.name} owes {inr(round(total))} and has no email on file",
                        "Add an email address so I can send reminders, or call them.",
                        evidence=evidence,
                        doc_type="customer",
                        doc_id=str(cid),
                    )
                )
                continue
            subject, opener = _tone(oldest)
            table = "\n".join(f"- {r.number}, due {r.due_date:%d %b %Y}, {inr(r.outstanding)}" for r in rows)
            body = (
                f"Dear {cust.name} team,\n\n{opener}\n\n{table}\n\nTotal outstanding: {inr(total)}\n\n"
                f"Thank you,\nAccounts, {company}"
            )
            plan.proposals.append(
                Proposal(
                    "o2c.send_reminder",
                    {
                        "customer_id": str(cid),
                        "invoice_ids": [str(r.id) for r in rows],
                        "subject": f"{subject} ({company})",
                        "body": body,
                    },
                    confidence=0.95,
                    reason=f"{count(len(rows), 'invoice')}, oldest {oldest} days overdue",
                    title=f"Remind {cust.name} about {inr(round(total))}",
                    evidence=evidence,
                )
            )
        plan.summary = f"{count(len(plan.proposals), 'reminder')}, {count(len(plan.flags), 'flag')}"
        return plan


register(Collections())
