"""Payroll prep: gets the month's payroll ready to check, and says what stands in the way.

Near the month end it calculates the month's payroll as a draft (a draft posts nothing and
pays nobody; a person checks it and submits it). It also prepares last month's if that was
missed. Alongside, it flags people with no salary, leave requests nobody has decided, a draft
that moved a lot against last month, a draft still waiting close to pay day, salaries posted
but not paid after pay day, and PF, ESI, professional tax and TDS coming due or overdue.

What it reads is pay data, so its runs and Inbox items are only shown to people who can see
pay (``read:pay.*``).
"""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from typing import ClassVar

from sqlalchemy import select

from ..kernel.models import InboxItem
from ..kernel.money import inr
from ..kernel.text import count, days
from ..modules.hr import service as hs
from ..modules.hr.models import Employee, LeaveEntry, PayrollRun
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


def _s(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


class PayrollPrep:
    name: ClassVar[str] = "payroll_prep"
    reads_untrusted: ClassVar[bool] = False

    def plan(self, actx: AgentCtx) -> Plan:
        ctx = actx.ctx
        plan = Plan()
        if not hs.enabled(ctx):
            plan.summary = "HR and payroll are off for this company"
            return plan
        today = ctx.today
        from_day = int(actx.setting("prepare_from_day", 25))
        warn = int(actx.setting("due_warn_days", 5))
        change_flag = Decimal(str(actx.setting("change_flag_pct", 10)))
        seen = _open_keys(actx, self.name)
        people = list(ctx.session.execute(select(Employee).order_by(Employee.code)).scalars())

        this_month = hs.month_start(today)
        months = [hs.prev_month(this_month)]
        if today.day >= from_day:
            months.append(this_month)

        for m in months:
            worked = [e for e in people if hs.worked_in(e, m)]
            if not worked or hs.run_for(ctx, m) is not None:
                continue
            later = ctx.session.execute(
                select(PayrollRun.id).where(PayrollRun.status.in_(hs.POSTED), PayrollRun.period > m)
            ).first()
            if later:
                continue
            paid = [e for e in worked if hs.salary_on(ctx, e.id, hs.month_end(m)) is not None]
            if not paid:
                continue
            late = m < this_month
            plan.proposals.append(
                Proposal(
                    "hr.create_payroll_run",
                    {"period": m.isoformat()},
                    confidence=0.9,
                    reason=(
                        f"{hs.month_label(m)} payroll has not been prepared"
                        + (" and the month is over" if late else f"; salaries are due on {hs.pay_date(ctx, m)}")
                        + f". {_s(len(paid), 'person')} with a salary worked in it."
                    ),
                    title=f"Prepare {hs.month_label(m)} payroll for {_s(len(paid), 'person')}",
                    evidence={"month": hs.month_label(m), "people": len(paid), "pay_date": hs.pay_date(ctx, m)},
                )
            )

        due = hs.month_start(today) if today.day >= from_day else hs.prev_month(this_month)
        for e in people:
            if not hs.worked_in(e, due) or hs.salary_on(ctx, e.id, hs.month_end(due)) is not None:
                continue
            key = f"nosalary:{e.id}"
            if key in seen:
                continue
            plan.flags.append(
                Flag(
                    f"Set a salary for {e.name}",
                    f"{e.code} works here from {e.join_date.isoformat()} but has no salary, so "
                    f"{hs.month_label(due)} payroll leaves them out.",
                    1.0,
                    {"employee": e.code, "join_date": e.join_date.isoformat()},
                    "employee",
                    key,
                )
            )

        names = {e.id: e for e in people}
        for le in ctx.session.execute(
            select(LeaveEntry).where(LeaveEntry.status == "requested").order_by(LeaveEntry.created_at)
        ).scalars():
            asked = le.created_at.date()
            if (today - asked).days < 3 and le.from_date > today + timedelta(days=2):
                continue
            key = f"leave:{le.id}"
            if key in seen:
                continue
            e = names[le.employee_id]
            pol = ctx.config.hr.leave.get(le.kind)
            label = pol.label.lower() if pol else le.kind
            unpaid = " It is unpaid, so it changes their pay." if pol and not pol.paid else ""
            plan.flags.append(
                Flag(
                    f"Decide {e.name}'s {label}",
                    f"{e.name} asked on {asked.isoformat()} for {days(le.days)} from {le.from_date.isoformat()} "
                    f"to {le.to_date.isoformat()}.{unpaid}",
                    0.9,
                    {"employee": e.code, "kind": le.kind, "days": le.days, "from": le.from_date.isoformat()},
                    "leave",
                    key,
                )
            )

        for run in ctx.session.execute(select(PayrollRun).where(PayrollRun.status == "draft")).scalars():
            prev = hs.last_posted_run(ctx, run.period)
            change = hs.change_pct(run.gross, prev.gross if prev else None)
            pay_by = hs.pay_date(ctx, run.period)
            if prev is not None and abs(change) > change_flag and f"change:{run.id}" not in seen:
                before = {ln.employee_id: ln.gross for ln in prev.lines}
                moves = sorted(
                    ((names[ln.employee_id], ln.gross - before.get(ln.employee_id, Z)) for ln in run.lines),
                    key=lambda x: -abs(x[1]),
                )
                left = [names[i] for i in before if i not in {ln.employee_id for ln in run.lines}]
                top = [f"{e.name} {'+' if d >= 0 else ''}{inr(d)}" for e, d in moves[:3] if d]
                top += [f"{e.name} not in this month" for e in left[:2]]
                plan.flags.append(
                    Flag(
                        f"{hs.month_label(run.period)} payroll is {abs(change)}% "
                        f"{'above' if change > 0 else 'below'} {hs.month_label(prev.period)}",
                        f"Gross {inr(run.gross)} against {inr(prev.gross)}. Biggest moves: "
                        + ("; ".join(top) if top else "spread across everyone")
                        + ". Check it before submitting; above 10% it needs a finance head.",
                        0.9,
                        {"run": run.number, "gross": run.gross, "previous": prev.gross, "change_pct": change},
                        "payroll_run",
                        f"change:{run.id}",
                    )
                )
            if (pay_by - today).days <= warn and f"post:{run.id}" not in seen:
                plan.flags.append(
                    Flag(
                        f"Check and submit {hs.month_label(run.period)} payroll",
                        f"{run.number} is ready as a draft for {_s(len(run.lines), 'person')}, net {inr(run.net)}. "
                        f"Salaries are due on {pay_by.isoformat()}.",
                        0.9,
                        {"run": run.number, "net": run.net, "pay_date": pay_by.isoformat()},
                        "payroll_run",
                        f"post:{run.id}",
                    )
                )

        for run in ctx.session.execute(select(PayrollRun).where(PayrollRun.status == "submitted")).scalars():
            pay_by = hs.pay_date(ctx, run.period)
            key = f"unpaid:{run.id}"
            if pay_by >= today or key in seen:
                continue
            plan.flags.append(
                Flag(
                    f"{hs.month_label(run.period)} salaries are not recorded as paid",
                    f"{run.number} was posted with net pay of {inr(run.net)}, due on {pay_by.isoformat()}. "
                    "If the bank transfer went out, record it; if not, staff are waiting.",
                    0.95,
                    {"run": run.number, "net": run.net, "pay_date": pay_by.isoformat()},
                    "payroll_run",
                    key,
                )
            )

        for d in hs.dues(ctx):
            if d["status"] == "paid" or d["days_to_due"] > warn:
                continue
            key = f"due:{d['kind']}:{d['period'].isoformat()}"
            if key in seen:
                continue
            when = (
                f"was due on {d['due_date'].isoformat()}"
                if d["status"] == "overdue"
                else f"is due on {d['due_date'].isoformat()}"
            )
            late = " Interest and penalties run from the due date." if d["status"] == "overdue" else ""
            plan.flags.append(
                Flag(
                    f"Pay {d['label']} for {d['month']}",
                    f"{inr(d['left'])} {when}.{late}",
                    1.0 if d["status"] == "overdue" else 0.9,
                    {"kind": d["kind"], "month": d["month"], "left": d["left"], "due_date": d["due_date"].isoformat()},
                    "payroll_run",
                    key,
                )
            )

        plan.summary = f"{count(len(plan.proposals), 'payroll')} prepared, {_s(len(plan.flags), 'thing')} flagged"
        return plan


register(PayrollPrep())
