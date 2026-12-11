"""Project arithmetic: who is logging time, what is billed, what is left, what it cost.

Labour cost is pay data. Each approved time entry carries the cost rate of its person on
that date (monthly salary plus the employer's PF and ESI, over the standard hours in a
month), and only people who can see pay are shown costs and margins.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Iterable
from dataclasses import dataclass, field
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import func, select

from ...kernel.context import Ctx
from ...kernel.errors import InvalidState, NotFound
from ...kernel.models import User
from ..hr import service as hs
from ..hr.models import Employee, SalaryStructure
from ..o2c.models import SalesInvoice
from .models import Milestone, Project, ProjectExpense, ProjectMember, TimeEntry

Z = Decimal("0")
CENT = Decimal("0.01")
HUNDRED = Decimal("100")
EDLI_WAGE_CAP = Decimal("15000")
OPEN = ("active", "on_hold")


def money(x: Decimal) -> Decimal:
    return x.quantize(CENT, rounding=ROUND_HALF_UP)


def fmt_hours(h: Decimal) -> str:
    """6.50 -> "6.5", 8.00 -> "8"."""
    s = format(h.normalize(), "f")
    return s


def hours_label(h: Decimal) -> str:
    return f"{fmt_hours(h)} hour{'' if h == 1 else 's'}"


def require_enabled(ctx: Ctx) -> None:
    if not ctx.config.projects.enabled:
        raise InvalidState("projects are not switched on for this company")


def project(ctx: Ctx, ref: uuid.UUID | str, *, lock: bool = False) -> Project:
    q = select(Project)
    q = q.where(Project.id == ref) if isinstance(ref, uuid.UUID) else q.where(func.upper(Project.code) == ref.upper())
    if lock:
        q = q.with_for_update()
    p = ctx.session.execute(q).scalar_one_or_none()
    if p is None:
        raise NotFound(f"project {ref} not found")
    return p


def project_ref(ctx: Ctx, project_id: uuid.UUID | None, code: str | None, *, lock: bool = False) -> Project:
    ref: uuid.UUID | str = project_id if project_id is not None else (code or "")
    return project(ctx, ref, lock=lock)


def member(ctx: Ctx, p: Project, employee_id: uuid.UUID) -> ProjectMember | None:
    return ctx.session.execute(
        select(ProjectMember).where(ProjectMember.project_id == p.id, ProjectMember.employee_id == employee_id)
    ).scalar_one_or_none()


def actor_employee(ctx: Ctx) -> Employee | None:
    """The employee record of the signed-in person, matched on their email."""
    if ctx.actor.type != "user":
        return None
    try:
        uid = uuid.UUID(ctx.actor.id)
    except ValueError:
        return None
    user = ctx.session.get(User, uid)
    if user is None:
        return None
    return ctx.session.execute(
        select(Employee).where(func.lower(Employee.email) == user.email.lower(), Employee.status == "active")
    ).scalar_one_or_none()


# ------------------------------------------------------------------ cost


def monthly_cost(ctx: Ctx, emp: Employee, sal: SalaryStructure) -> Decimal:
    """Gross salary plus what the employer pays on it (PF, its charges and ESI)."""
    cfg = ctx.config.hr
    gross = sal.gross
    extra = Z
    if cfg.pf.enabled and emp.pf_member:
        p = cfg.pf
        wage = min(sal.basic, p.wage_ceiling) if p.cap_at_ceiling else sal.basic
        extra += hs.rupees(wage * p.employer_pct / HUNDRED)
        extra += hs.rupees(wage * p.admin_pct / HUNDRED + min(wage, EDLI_WAGE_CAP) * p.edli_pct / HUNDRED)
    if cfg.esi.enabled and emp.esi_member and gross <= cfg.esi.gross_limit:
        extra += (gross * cfg.esi.employer_pct / HUNDRED).quantize(Decimal("1"), rounding=ROUND_CEILING)
    return gross + extra


def standard_hours(ctx: Ctx) -> Decimal:
    c = ctx.config.projects
    return c.hours_per_day * c.days_per_month


def cost_rate(ctx: Ctx, emp: Employee, on: dt.date) -> Decimal | None:
    """Cost of one hour of this person on that date, or None with no salary on file."""
    sal = hs.salary_on(ctx, emp.id, on)
    if sal is None:
        return None
    return money(monthly_cost(ctx, emp, sal) / standard_hours(ctx))


# ------------------------------------------------------------------ billing


def live_invoices(ctx: Ctx, ids: Iterable[uuid.UUID | None]) -> dict[uuid.UUID, SalesInvoice]:
    """Invoices among ``ids`` that are not cancelled: work on them counts as billed."""
    wanted = {i for i in ids if i is not None}
    if not wanted:
        return {}
    rows = ctx.session.execute(
        select(SalesInvoice).where(SalesInvoice.id.in_(wanted), SalesInvoice.status != "cancelled")
    ).scalars()
    return {r.id: r for r in rows}


def entries(ctx: Ctx, p: Project, *, statuses: tuple[str, ...] | None = None) -> list[TimeEntry]:
    q = select(TimeEntry).where(TimeEntry.project_id == p.id)
    if statuses:
        q = q.where(TimeEntry.status.in_(statuses))
    return list(ctx.session.execute(q.order_by(TimeEntry.date, TimeEntry.created_at)).scalars())


def expenses(ctx: Ctx, p: Project) -> list[ProjectExpense]:
    return list(
        ctx.session.execute(
            select(ProjectExpense).where(ProjectExpense.project_id == p.id).order_by(ProjectExpense.date)
        ).scalars()
    )


@dataclass
class Unbilled:
    time: list[TimeEntry] = field(default_factory=list)
    milestones: list[Milestone] = field(default_factory=list)
    expenses: list[ProjectExpense] = field(default_factory=list)

    @property
    def time_value(self) -> Decimal:
        return sum((e.value for e in self.time), Z)

    @property
    def amount(self) -> Decimal:
        return self.time_value + sum((m.amount for m in self.milestones), Z) + sum((x.amount for x in self.expenses), Z)

    @property
    def empty(self) -> bool:
        return not (self.time or self.milestones or self.expenses)


def unbilled(ctx: Ctx, p: Project, *, upto: dt.date | None = None) -> Unbilled:
    """Approved billable time, finished milestones and billable expenses not on a live invoice."""
    out = Unbilled()
    if p.billing == "internal":
        return out
    ts = [e for e in entries(ctx, p, statuses=("approved",)) if e.billable and not e.written_off]
    xs = [x for x in expenses(ctx, p) if x.billable]
    ms = [m for m in p.milestones if m.status == "done"]
    live = live_invoices(ctx, [r.invoice_id for r in [*ts, *xs, *ms]])
    if p.billing == "time_material":
        out.time = [e for e in ts if e.invoice_id not in live and (upto is None or e.date <= upto)]
    out.milestones = [m for m in ms if m.invoice_id not in live]
    out.expenses = [x for x in xs if x.invoice_id not in live and (upto is None or x.date <= upto)]
    return out


@dataclass
class Totals:
    hours: Decimal = Z  # approved
    hours_waiting: Decimal = Z  # submitted, not yet decided
    billable_hours: Decimal = Z
    written_off_hours: Decimal = Z
    billed: Decimal = Z  # on invoices that are not cancelled, before GST
    unbilled: Decimal = Z
    labour_cost: Decimal = Z
    expense_cost: Decimal = Z
    no_cost_hours: Decimal = Z  # approved hours of people with no salary on file
    invoices: list[SalesInvoice] = field(default_factory=list)

    @property
    def cost(self) -> Decimal:
        return self.labour_cost + self.expense_cost

    @property
    def earned(self) -> Decimal:
        return self.billed + self.unbilled


def totals(ctx: Ctx, p: Project) -> Totals:
    t = Totals()
    ts = entries(ctx, p)
    xs = expenses(ctx, p)
    live = live_invoices(ctx, [r.invoice_id for r in [*ts, *xs, *p.milestones]])
    for e in ts:
        if e.status == "submitted":
            t.hours_waiting += e.hours
        if e.status != "approved":
            continue
        t.hours += e.hours
        if e.cost_rate is None:
            t.no_cost_hours += e.hours
        else:
            t.labour_cost += money(e.hours * e.cost_rate)
        if e.written_off:
            t.written_off_hours += e.hours
        elif e.billable:
            t.billable_hours += e.hours
            if e.invoice_id in live:
                t.billed += e.value
    for m in p.milestones:
        if m.status == "done" and m.invoice_id in live:
            t.billed += m.amount
    for x in xs:
        t.expense_cost += x.amount
        if x.billable and x.invoice_id in live:
            t.billed += x.amount
    t.unbilled = unbilled(ctx, p).amount
    t.invoices = sorted(live.values(), key=lambda i: (i.date, i.number))
    return t


def pct_of(part: Decimal, whole: Decimal) -> Decimal | None:
    if whole <= 0:
        return None
    return (part * HUNDRED / whole).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)


def summary(ctx: Ctx, p: Project, *, pay: bool) -> dict[str, Any]:
    """Figures for a project. Costs and margins only when ``pay`` (they come from salaries)."""
    t = totals(ctx, p)
    out: dict[str, Any] = {
        "hours": t.hours,
        "hours_waiting": t.hours_waiting,
        "billable_hours": t.billable_hours,
        "written_off_hours": t.written_off_hours,
        "billed": t.billed,
        "unbilled": t.unbilled,
        "budget_hours_used_pct": pct_of(t.hours, p.budget_hours),
        "contract_left": (p.contract_value - t.billed) if p.billing == "fixed" else None,
        "invoices": [
            {"id": str(i.id), "number": i.number, "date": i.date, "status": i.status, "total": i.grand_total}
            for i in t.invoices
        ],
    }
    if pay:
        out.update(
            labour_cost=t.labour_cost,
            expense_cost=t.expense_cost,
            cost=t.cost,
            no_cost_hours=t.no_cost_hours,
            budget_cost_used_pct=pct_of(t.cost, p.budget_cost),
            margin=t.earned - t.cost,
            margin_pct=pct_of(t.earned - t.cost, t.earned),
        )
    else:
        out["expense_cost"] = t.expense_cost
    return out


def day_hours(ctx: Ctx, employee_id: uuid.UUID, on: dt.date) -> Decimal:
    """Hours one person has logged on a day across all projects (rejected time aside)."""
    v = ctx.session.execute(
        select(func.coalesce(func.sum(TimeEntry.hours), 0)).where(
            TimeEntry.employee_id == employee_id, TimeEntry.date == on, TimeEntry.status != "rejected"
        )
    ).scalar_one()
    return Decimal(v)
