"""Credit guard: watches exposure against credit limits and long-overdue balances."""

from __future__ import annotations

from decimal import Decimal
from typing import ClassVar

from sqlalchemy import func, select

from ..kernel.money import inr
from ..kernel.text import count
from ..modules.o2c.commands import UNPAID, exposure
from ..modules.o2c.models import Customer, SalesInvoice
from .base import AgentCtx, Flag, Plan, Proposal, register


class CreditGuard:
    name: ClassVar[str] = "credit_guard"
    reads_untrusted: ClassVar[bool] = False

    def plan(self, actx: AgentCtx) -> Plan:
        ctx = actx.ctx
        ratio_alert = Decimal(str(actx.setting("exposure_ratio_alert", 0.9)))
        overdue_alert = int(actx.setting("overdue_days_alert", 60))
        plan = Plan()
        oldest_due = dict(
            ctx.session.execute(
                select(SalesInvoice.customer_id, func.min(SalesInvoice.due_date))
                .where(SalesInvoice.status.in_(UNPAID))
                .group_by(SalesInvoice.customer_id)
            ).all()
        )
        for c in ctx.session.execute(select(Customer).where(Customer.is_active.is_(True))).scalars():
            if c.credit_hold:
                continue
            due = oldest_due.get(c.id)
            days = (ctx.today - due).days if due else 0
            exp = exposure(ctx, c.id)
            evidence = {"exposure": str(exp), "credit_limit": str(c.credit_limit), "oldest_overdue_days": max(days, 0)}
            if days >= overdue_alert:
                plan.proposals.append(
                    Proposal(
                        "o2c.set_credit_hold",
                        {
                            "customer_id": str(c.id),
                            "hold": True,
                            "reason": f"Invoices {days} days overdue; exposure {inr(round(exp))}",
                        },
                        confidence=0.9,
                        reason=f"oldest invoice {days} days overdue",
                        title=f"Put {c.name} on credit hold",
                        evidence=evidence,
                    )
                )
            elif c.credit_limit > 0 and exp >= c.credit_limit * ratio_alert:
                pct = exp / c.credit_limit * 100
                plan.flags.append(
                    Flag(
                        f"{c.name} is at {pct:.0f}% of its credit limit",
                        f"Exposure {inr(round(exp))} against a limit of {inr(round(c.credit_limit))}. New orders may need "
                        "finance approval.",
                        confidence=0.95,
                        evidence=evidence,
                        doc_type="customer",
                        doc_id=str(c.id),
                    )
                )
        plan.summary = f"{count(len(plan.proposals), 'hold')} suggested, {count(len(plan.flags), 'watch flag')}"
        return plan


register(CreditGuard())
