"""Project watch: gets project billing ready and says which projects need a person.

Each morning it drafts an invoice for every billable project with approved hours or
expenses from past months (once they add up to ``min_invoice``) or with milestones that are
done but not billed. A draft posts nothing and sends nothing; a person checks and submits
it. It also flags budgets nearly used up, time waiting for approval, milestones past their
date, projects past their end date and active projects where nobody has logged time.

Budget flags give percentages only: costs come from salaries and stay with people who can
see pay.
"""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from typing import ClassVar

from sqlalchemy import func, select

from ..kernel.models import InboxItem
from ..kernel.money import inr
from ..kernel.text import count
from ..modules.proj import service as ps
from ..modules.proj.models import Project, TimeEntry
from .base import AgentCtx, Flag, Plan, Proposal, register

Z = Decimal("0")


def _open_keys(actx: AgentCtx, name: str) -> set[str]:
    return set(
        actx.ctx.session.execute(
            select(InboxItem.doc_id).where(
                InboxItem.status == "open", InboxItem.source == name, InboxItem.doc_id.is_not(None)
            )
        ).scalars()
    )


class ProjectWatch:
    name: ClassVar[str] = "project_watch"
    reads_untrusted: ClassVar[bool] = False

    def plan(self, actx: AgentCtx) -> Plan:
        ctx = actx.ctx
        plan = Plan()
        if not ctx.config.projects.enabled:
            plan.summary = "projects are off for this company"
            return plan
        today = ctx.today
        min_invoice = Decimal(str(actx.setting("min_invoice", 5000)))
        warn_pct = Decimal(str(actx.setting("budget_warn_pct", 80)))
        approve_after = int(actx.setting("approve_after_days", 3))
        quiet_days = int(actx.setting("quiet_days", 14))
        seen = _open_keys(actx, self.name)
        last_month_end = today.replace(day=1) - timedelta(days=1)
        projects = list(
            ctx.session.execute(select(Project).where(Project.status.in_(ps.OPEN)).order_by(Project.code)).scalars()
        )

        for p in projects:
            # ---- billing
            if p.billing != "internal" and p.customer_id and p.item_id:
                ub = ps.unbilled(ctx, p, upto=last_month_end)
                due = ub.amount
                if ub.milestones or (due >= min_invoice and (ub.time or ub.expenses)):
                    parts = []
                    if ub.time:
                        hours = sum((t.hours for t in ub.time), Z)
                        parts.append(f"{ps.fmt_hours(hours)} approved hours ({inr(ub.time_value)})")
                    if ub.milestones:
                        parts.append(
                            "finished milestone"
                            + ("s " if len(ub.milestones) > 1 else " ")
                            + ", ".join(m.name for m in ub.milestones)
                        )
                    if ub.expenses:
                        parts.append(f"{count(len(ub.expenses), 'billable expense')}")
                    plan.proposals.append(
                        Proposal(
                            "proj.create_invoice",
                            {"code": p.code, "upto": last_month_end.isoformat()},
                            confidence=0.9,
                            reason=f"{p.code} has {'; '.join(parts)} not billed, {inr(due)} before GST.",
                            title=f"Draft a {inr(due)} invoice for {p.code} {p.name}",
                            evidence={"project": p.code, "amount": due, "upto": last_month_end.isoformat()},
                        )
                    )

            if p.status != "active":
                continue
            t = ps.totals(ctx, p)

            # ---- budgets (percentages only)
            for kind, used, budget, unit in (
                ("hours", t.hours, p.budget_hours, "budget hours"),
                ("cost", t.cost, p.budget_cost, "cost budget"),
            ):
                pct = ps.pct_of(used, budget)
                if pct is None or pct < warn_pct:
                    continue
                level = 100 if pct >= 100 else int(warn_pct)
                key = f"budget:{kind}:{p.id}:{level}"
                if key in seen:
                    continue
                over = pct >= 100
                plan.flags.append(
                    Flag(
                        f"{p.code} has used {pct}% of its {unit}",
                        (
                            f"{p.name} is {'over' if over else 'close to'} its {unit}"
                            + (
                                f" ({ps.fmt_hours(t.hours)} of {ps.fmt_hours(p.budget_hours)} hours)"
                                if kind == "hours"
                                else ""
                            )
                            + ". Agree more budget with the client or plan the rest of the work around it."
                        ),
                        0.95 if over else 0.85,
                        {"project": p.code, "used_pct": pct, "kind": kind},
                        "project",
                        key,
                    )
                )

            # ---- time waiting for approval
            waiting = [
                e
                for e in ps.entries(ctx, p, statuses=("submitted",))
                if (today - e.created_at.date()).days >= approve_after
            ]
            if waiting:
                key = f"wait:{waiting[0].id}"
                if key not in seen:
                    hours = sum((e.hours for e in waiting), Z)
                    plan.flags.append(
                        Flag(
                            f"Approve {ps.hours_label(hours)} on {p.code}",
                            f"{len(waiting)} time entr{'y has' if len(waiting) == 1 else 'ies have'} waited "
                            f"{approve_after} days or more. Unapproved time is neither billed nor costed.",
                            0.9,
                            {"project": p.code, "entries": len(waiting), "hours": hours},
                            "project",
                            key,
                        )
                    )

            # ---- late milestones
            for m in p.milestones:
                if m.status != "open" or m.due_date is None or m.due_date >= today:
                    continue
                key = f"late:{m.id}"
                if key in seen:
                    continue
                money = f" {inr(m.amount)} is billed when it is done." if m.amount else ""
                plan.flags.append(
                    Flag(
                        f"{p.code} milestone {m.name} is late",
                        f"It was due on {m.due_date.isoformat()}.{money} Mark it done, or agree a new date.",
                        0.9,
                        {"project": p.code, "milestone": m.name, "due_date": m.due_date.isoformat()},
                        "project",
                        key,
                    )
                )

            # ---- past the end date
            if p.end_date and p.end_date < today:
                key = f"end:{p.id}:{p.end_date.isoformat()}"
                if key not in seen:
                    plan.flags.append(
                        Flag(
                            f"{p.code} is past its end date",
                            f"{p.name} was to end on {p.end_date.isoformat()}. Complete it, put it on hold, "
                            "or move the date.",
                            0.85,
                            {"project": p.code, "end_date": p.end_date.isoformat()},
                            "project",
                            key,
                        )
                    )

            # ---- nobody logging time
            if any(m.active for m in p.members) and (today - p.start_date).days >= quiet_days:
                last = ctx.session.execute(
                    select(func.max(TimeEntry.date)).where(TimeEntry.project_id == p.id)
                ).scalar_one()
                if last is None or (today - last).days >= quiet_days:
                    since = last or p.start_date
                    key = f"quiet:{p.id}:{since.isoformat()}"
                    if key not in seen:
                        plan.flags.append(
                            Flag(
                                f"Nobody has logged time on {p.code} for {(today - since).days} days",
                                f"{p.name} is active with a team, but the last time was logged on "
                                f"{since.isoformat()}. Put it on hold if work has stopped.",
                                0.8,
                                {"project": p.code, "last_logged": since.isoformat()},
                                "project",
                                key,
                            )
                        )

        plan.summary = f"{count(len(plan.proposals), 'invoice')} drafted, {count(len(plan.flags), 'thing')} flagged"
        return plan


register(ProjectWatch())
