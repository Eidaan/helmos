"""Payroll arithmetic and the lookups the commands and reads share.

The calculations follow the public Indian rules as configured in the pack (``hr.yaml``):

* Pay is prorated by payable days: days in the month, less days before joining or after
  leaving, less approved unpaid leave (loss of pay).
* PF is on earned basic, capped at the wage ceiling when the pack says so. The employer's
  12% splits into the pension scheme (8.33% of wages up to the ceiling, so at most 1,250) and
  the rest to the provident fund; admin charges and EDLI come on top.
* ESI applies while the monthly gross salary is within the limit; contributions round up to
  the next rupee, as ESIC does.
* Professional tax comes from the state's monthly slabs (some states take more in February).
* TDS is projected over the financial year: earnings so far plus this month for every month
  left, less the standard deduction, taxed on the slabs with the rebate (and marginal relief)
  and cess. What is still owed is spread over the months left. Surcharge is not computed.
* An open salary advance is recovered by its monthly instalment, never more than is left on it
  or than the month's take-home after statutory deductions.
* Full and final settlement: earned leave left is encashed at basic / 26 a day; gratuity under
  the Payment of Gratuity Act is 15 days' basic (basic / 26) for each completed year of service,
  a part year over six months counting as a year, once service reaches five years (four years
  and 240 days in practice), capped at 20 lakh.
"""

from __future__ import annotations

import calendar
import datetime as dt
import uuid
from dataclasses import dataclass, field
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import func, select

from ...kernel.config import HrConfig, PtSlab
from ...kernel.context import Ctx
from ...kernel.errors import InvalidInput, InvalidState, NotFound
from ...kernel.numbering import fiscal_year
from .models import (
    Employee,
    EmployeeLoan,
    LeaveEntry,
    PayrollLine,
    PayrollRun,
    SalaryStructure,
    StatutoryPayment,
)

Z = Decimal("0")
ONE = Decimal("1")
HALF = Decimal("0.5")
HUNDRED = Decimal("100")
RUPEE = Decimal("1")
EPS_WAGE_CAP = Decimal("15000")  # the pension scheme is always on wages up to 15,000
POSTED = ("submitted", "paid")
STATUTORY = ("pf", "esi", "pt", "tds")


def rupees(x: Decimal) -> Decimal:
    return x.quantize(RUPEE, rounding=ROUND_HALF_UP)


def rupees_up(x: Decimal) -> Decimal:
    return x.quantize(RUPEE, rounding=ROUND_CEILING)


def pct(base: Decimal, rate: Decimal) -> Decimal:
    return base * rate / HUNDRED


# ------------------------------------------------------------------ lookups


def enabled(ctx: Ctx) -> bool:
    return ctx.config.hr.enabled


def require_enabled(ctx: Ctx) -> None:
    if not enabled(ctx):
        raise InvalidState("HR and payroll are not switched on for this company")


def employee(ctx: Ctx, ref: uuid.UUID | str, *, lock: bool = False) -> Employee:
    q = select(Employee)
    q = q.where(Employee.id == ref) if isinstance(ref, uuid.UUID) else q.where(Employee.code == ref)
    if lock:
        q = q.with_for_update()
    e = ctx.session.execute(q).scalar_one_or_none()
    if e is None:
        raise NotFound(f"employee {ref} not found")
    return e


def employee_ref(ctx: Ctx, employee_id: uuid.UUID | None, code: str | None, *, lock: bool = False) -> Employee:
    if employee_id is not None:
        return employee(ctx, employee_id, lock=lock)
    if code is None:
        raise InvalidInput("give employee_id or code")
    return employee(ctx, code, lock=lock)


def salary_on(ctx: Ctx, employee_id: uuid.UUID, on: dt.date) -> SalaryStructure | None:
    return ctx.session.execute(
        select(SalaryStructure)
        .where(SalaryStructure.employee_id == employee_id, SalaryStructure.effective_from <= on)
        .order_by(SalaryStructure.effective_from.desc())
        .limit(1)
    ).scalar_one_or_none()


def salary_history(ctx: Ctx, employee_id: uuid.UUID) -> list[SalaryStructure]:
    return list(
        ctx.session.execute(
            select(SalaryStructure)
            .where(SalaryStructure.employee_id == employee_id)
            .order_by(SalaryStructure.effective_from)
        ).scalars()
    )


def month_start(d: dt.date) -> dt.date:
    return d.replace(day=1)


def month_end(d: dt.date) -> dt.date:
    return d.replace(day=calendar.monthrange(d.year, d.month)[1])


def next_month(d: dt.date) -> dt.date:
    return (month_end(d) + dt.timedelta(days=1)).replace(day=1)


def prev_month(d: dt.date) -> dt.date:
    return month_start(month_start(d) - dt.timedelta(days=1))


def fmt_days(x: Decimal) -> str:
    return f"{x.normalize():f}"


def month_label(d: dt.date) -> str:
    return d.strftime("%B %Y")


def fy_bounds(ctx: Ctx, d: dt.date) -> tuple[dt.date, dt.date]:
    m = ctx.config.company.fiscal_year_start_month
    a, _ = fiscal_year(d, m)
    start = dt.date(a, m, 1)
    end = dt.date(a + 1, m, 1) - dt.timedelta(days=1)
    return start, end


def months_left(ctx: Ctx, period: dt.date) -> int:
    """Months from ``period`` to the end of its financial year, this month included."""
    _, end = fy_bounds(ctx, period)
    return (end.year - period.year) * 12 + end.month - period.month + 1


def pay_date(ctx: Ctx, period: dt.date) -> dt.date:
    return next_month(period).replace(day=ctx.config.hr.pay_day)


def statutory_due(kind: str, period: dt.date) -> dt.date:
    """When a month's dues have to be paid: PF and ESI by the 15th of the next month, TDS by
    the 7th, professional tax by the end of the next month (most states)."""
    nxt = next_month(period)
    if kind in ("pf", "esi"):
        return nxt.replace(day=15)
    if kind == "tds":
        return nxt.replace(day=7)
    return month_end(nxt)


def overlap_days(a0: dt.date, a1: dt.date, b0: dt.date, b1: dt.date) -> int:
    lo, hi = max(a0, b0), min(a1, b1)
    return max(0, (hi - lo).days + 1)


def leave_days(from_date: dt.date, to_date: dt.date, half_day: bool) -> Decimal:
    if to_date < from_date:
        raise InvalidInput("the leave ends before it starts")
    if half_day:
        if from_date != to_date:
            raise InvalidInput("a half day is a single date")
        return HALF
    return Decimal((to_date - from_date).days + 1)


def unpaid_kinds(cfg: HrConfig) -> set[str]:
    return {k for k, p in cfg.leave.items() if not p.paid}


def lop_days(ctx: Ctx, emp: Employee, start: dt.date, end: dt.date) -> Decimal:
    """Approved unpaid leave that falls inside [start, end]."""
    kinds = unpaid_kinds(ctx.config.hr)
    if not kinds:
        return Z
    rows = ctx.session.execute(
        select(LeaveEntry).where(
            LeaveEntry.employee_id == emp.id,
            LeaveEntry.status == "approved",
            LeaveEntry.kind.in_(kinds),
            LeaveEntry.from_date <= end,
            LeaveEntry.to_date >= start,
        )
    ).scalars()
    total = Z
    for le in rows:
        total += HALF if le.half_day else Decimal(overlap_days(le.from_date, le.to_date, start, end))
    return total


def leave_balance(ctx: Ctx, emp: Employee, kind: str, on: dt.date) -> dict[str, Decimal]:
    """Entitlement for the financial year (prorated from the joining month), what is taken
    and what is asked for but not decided yet."""
    pol = ctx.config.hr.leave.get(kind)
    if pol is None:
        raise InvalidInput(f"unknown leave kind {kind}; the policy has {', '.join(ctx.config.hr.leave) or 'none'}")
    fy0, fy1 = fy_bounds(ctx, on)
    first = max(fy0, month_start(emp.join_date))
    last = min(fy1, emp.exit_date or fy1)
    months = 0 if last < first else (last.year - first.year) * 12 + last.month - first.month + 1
    entitled = (pol.days_per_year * months / 12 * 2).quantize(ONE, rounding=ROUND_HALF_UP) / 2
    taken = pending = Z
    for le in ctx.session.execute(
        select(LeaveEntry).where(
            LeaveEntry.employee_id == emp.id,
            LeaveEntry.kind == kind,
            LeaveEntry.status.in_(("approved", "requested")),
            LeaveEntry.from_date <= fy1,
            LeaveEntry.to_date >= fy0,
        )
    ).scalars():
        if le.status == "approved":
            taken += le.days
        else:
            pending += le.days
    return {"entitled": entitled, "taken": taken, "pending": pending, "left": entitled - taken}


# ------------------------------------------------------------------ calculations


def pt_amount(cfg: HrConfig, state: str, gender: str | None, gross: Decimal, period: dt.date) -> Decimal:
    st = cfg.professional_tax.get(state)
    if st is None or gross <= 0:
        return Z
    slabs: list[PtSlab] = st.women if (gender == "female" and st.women) else st.slabs
    for s in slabs:
        if s.upto is None or gross <= s.upto:
            if period.month == 2 and s.february is not None:
                return s.february
            return s.amount
    return Z


def tax_on(cfg: HrConfig, income: Decimal) -> Decimal:
    """Annual income tax with rebate, marginal relief and cess (no surcharge)."""
    t = cfg.tds
    if income <= 0:
        return Z
    tax, lower = Z, Z
    for s in t.slabs:
        top = s.upto if s.upto is not None else income
        if income > lower:
            tax += pct(min(income, top) - lower, s.rate)
        if s.upto is None or income <= s.upto:
            break
        lower = s.upto
    if income <= t.rebate_upto:
        return Z
    tax = min(tax, income - t.rebate_upto)
    return rupees(tax + pct(tax, t.cess_pct))


@dataclass
class Ytd:
    gross: Decimal = Z
    tds: Decimal = Z


def ytd(ctx: Ctx, employee_id: uuid.UUID, period: dt.date) -> Ytd:
    """Gross and TDS from posted runs earlier in the same financial year."""
    fy0, _ = fy_bounds(ctx, period)
    g, t = ctx.session.execute(
        select(func.coalesce(func.sum(PayrollLine.gross), 0), func.coalesce(func.sum(PayrollLine.tds), 0))
        .join(PayrollRun, PayrollRun.id == PayrollLine.run_id)
        .where(
            PayrollLine.employee_id == employee_id,
            PayrollRun.status.in_(POSTED),
            PayrollRun.period >= fy0,
            PayrollRun.period < period,
        )
    ).one()
    return Ytd(Decimal(g), Decimal(t))


def projected_tds(ctx: Ctx, gross: Decimal, so_far: Ytd, period: dt.date) -> tuple[Decimal, Decimal]:
    """(this month's TDS, projected annual tax)."""
    t = ctx.config.hr.tds
    if not t.enabled:
        return Z, Z
    left = months_left(ctx, period)
    annual = so_far.gross + gross * left - t.standard_deduction
    tax = tax_on(ctx.config.hr, annual)
    owed = tax - so_far.tds
    if owed <= 0:
        return Z, tax
    return rupees(owed / left), tax


@dataclass
class PayCalc:
    days_in_month: int
    payable_days: Decimal
    lop_days: Decimal
    basic: Decimal = Z
    hra: Decimal = Z
    special: Decimal = Z
    other: Decimal = Z
    gross: Decimal = Z
    pf_wage: Decimal = Z
    pf_employee: Decimal = Z
    esi_employee: Decimal = Z
    pt: Decimal = Z
    tds: Decimal = Z
    pf_employer_eps: Decimal = Z
    pf_employer_epf: Decimal = Z
    pf_admin: Decimal = Z
    esi_employer: Decimal = Z
    annual_tax: Decimal = Z
    loan_id: uuid.UUID | None = None
    loan_recovery: Decimal = Z
    cost_centre: str | None = None
    notes: list[str] = field(default_factory=list)

    @property
    def deductions(self) -> Decimal:
        return self.pf_employee + self.esi_employee + self.pt + self.tds + self.loan_recovery

    @property
    def net(self) -> Decimal:
        return self.gross - self.deductions

    @property
    def employer(self) -> Decimal:
        return self.pf_employer_eps + self.pf_employer_epf + self.pf_admin + self.esi_employer

    def as_line(self) -> dict[str, Any]:
        keys = [
            "days_in_month",
            "payable_days",
            "lop_days",
            "basic",
            "hra",
            "special",
            "other",
            "gross",
            "pf_wage",
            "pf_employee",
            "esi_employee",
            "pt",
            "tds",
            "pf_employer_eps",
            "pf_employer_epf",
            "pf_admin",
            "esi_employer",
            "loan_id",
            "loan_recovery",
            "cost_centre",
        ]
        out: dict[str, Any] = {k: getattr(self, k) for k in keys}
        out["net"] = self.net
        out["notes"] = "; ".join(self.notes)
        return out


def worked_in(emp: Employee, period: dt.date) -> bool:
    return emp.join_date <= month_end(period) and (emp.exit_date is None or emp.exit_date >= period)


def compute(ctx: Ctx, emp: Employee, period: dt.date, sal: SalaryStructure | None = None) -> PayCalc:
    """One employee's pay for the month starting ``period``."""
    cfg = ctx.config.hr
    start, end = month_start(period), month_end(period)
    dim = end.day
    sal = sal or salary_on(ctx, emp.id, end)
    if sal is None:
        raise InvalidState(f"{emp.code} {emp.name} has no salary for {month_label(period)}")
    outside = Decimal(dim - overlap_days(emp.join_date, emp.exit_date or end, start, end))
    lop = min(lop_days(ctx, emp, max(start, emp.join_date), min(end, emp.exit_date or end)), Decimal(dim) - outside)
    payable = Decimal(dim) - outside - lop
    c = PayCalc(days_in_month=dim, payable_days=payable, lop_days=lop)
    ratio = payable / Decimal(dim)
    c.basic, c.hra, c.special, c.other = (rupees(x * ratio) for x in (sal.basic, sal.hra, sal.special, sal.other))
    c.gross = c.basic + c.hra + c.special + c.other
    if outside:
        c.notes.append(f"{fmt_days(outside)} {'day' if outside == 1 else 'days'} outside employment")
    if lop:
        c.notes.append(f"{fmt_days(lop)} {'day' if lop == 1 else 'days'} unpaid leave")

    if cfg.pf.enabled and emp.pf_member and c.basic > 0:
        p = cfg.pf
        c.pf_wage = min(c.basic, p.wage_ceiling) if p.cap_at_ceiling else c.basic
        c.pf_employee = rupees(pct(c.pf_wage, p.employee_pct))
        employer = rupees(pct(c.pf_wage, p.employer_pct))
        c.pf_employer_eps = min(rupees(pct(min(c.pf_wage, EPS_WAGE_CAP), p.eps_pct)), employer)
        c.pf_employer_epf = employer - c.pf_employer_eps
        c.pf_admin = rupees(pct(c.pf_wage, p.admin_pct) + pct(min(c.pf_wage, EPS_WAGE_CAP), p.edli_pct))

    if cfg.esi.enabled and emp.esi_member and sal.gross <= cfg.esi.gross_limit and c.gross > 0:
        c.esi_employee = rupees_up(pct(c.gross, cfg.esi.employee_pct))
        c.esi_employer = rupees_up(pct(c.gross, cfg.esi.employer_pct))

    c.pt = pt_amount(cfg, emp.state_code, emp.gender, c.gross, period)
    c.tds, c.annual_tax = projected_tds(ctx, c.gross, ytd(ctx, emp.id, period), period)
    if c.tds > 0 and not emp.pan:
        c.notes.append("no PAN on file")
    c.cost_centre = emp.cost_centre
    loan = open_loan(ctx, emp.id)
    if loan is not None and loan.start_period <= start and c.net > 0:
        c.loan_id = loan.id
        c.loan_recovery = min(loan.emi, loan.balance, c.net)
        c.notes.append(f"{loan.number} instalment {c.loan_recovery:,.0f}")
    if c.net < 0:
        raise InvalidState(f"{emp.code}'s deductions are more than their pay for {month_label(period)}")
    return c


def run_for(ctx: Ctx, period: dt.date) -> PayrollRun | None:
    return ctx.session.execute(
        select(PayrollRun).where(PayrollRun.period == period, PayrollRun.status != "cancelled")
    ).scalar_one_or_none()


def last_posted_run(ctx: Ctx, before: dt.date) -> PayrollRun | None:
    return ctx.session.execute(
        select(PayrollRun)
        .where(PayrollRun.status.in_(POSTED), PayrollRun.period < before)
        .order_by(PayrollRun.period.desc())
        .limit(1)
    ).scalar_one_or_none()


def change_pct(new: Decimal, old: Decimal | None) -> Decimal:
    if not old:
        return Z
    return ((new - old) / old * HUNDRED).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)


# ------------------------------------------------------------------ statutory dues

DUE_PARTS: dict[str, tuple[str, ...]] = {
    "pf": ("pf_employee", "pf_employer_eps", "pf_employer_epf", "pf_admin"),
    "esi": ("esi_employee", "esi_employer"),
    "pt": ("pt",),
    "tds": ("tds",),
}
DUE_ACCOUNT = {"pf": "pf_payable", "esi": "esi_payable", "pt": "pt_payable", "tds": "tds_salary_payable"}
DUE_LABEL = {"pf": "Provident fund", "esi": "ESI", "pt": "Professional tax", "tds": "TDS on salaries"}


def dues(ctx: Ctx) -> list[dict[str, Any]]:
    """What each posted month owes per statute, what is paid and what is left, oldest first."""
    rows: dict[tuple[str, dt.date], dict[str, Any]] = {}
    for run in ctx.session.execute(
        select(PayrollRun).where(PayrollRun.status.in_(POSTED)).order_by(PayrollRun.period)
    ).scalars():
        for kind, parts in DUE_PARTS.items():
            amt = sum((getattr(ln, p) for ln in run.lines for p in parts), Z)
            if amt:
                rows[(kind, run.period)] = {
                    "kind": kind,
                    "label": DUE_LABEL[kind],
                    "period": run.period,
                    "month": month_label(run.period),
                    "due": amt,
                    "paid": Z,
                    "due_date": statutory_due(kind, run.period),
                    "payments": [],
                }
    for sp in ctx.session.execute(select(StatutoryPayment).order_by(StatutoryPayment.paid_on)).scalars():
        r = rows.get((sp.kind, sp.period))
        if r is None:
            continue
        r["paid"] += sp.amount
        r["payments"].append({"amount": sp.amount, "paid_on": sp.paid_on, "reference": sp.reference})
    out = []
    for r in sorted(rows.values(), key=lambda x: (x["period"], STATUTORY.index(x["kind"]))):
        r["left"] = r["due"] - r["paid"]
        r["status"] = "paid" if r["left"] <= 0 else ("overdue" if r["due_date"] < ctx.today else "open")
        r["days_to_due"] = (r["due_date"] - ctx.today).days
        out.append(r)
    return out


# ------------------------------------------------------------------ advances and leaving


def open_loan(ctx: Ctx, employee_id: uuid.UUID) -> EmployeeLoan | None:
    return ctx.session.execute(
        select(EmployeeLoan).where(EmployeeLoan.employee_id == employee_id, EmployeeLoan.status == "open")
    ).scalar_one_or_none()


GRATUITY_CAP = Decimal("2000000")
GRATUITY_MIN_DAYS = 4 * 365 + 240  # five years, read as four years and 240 days by the courts


def service_years(join: dt.date, leave: dt.date) -> tuple[int, int]:
    """Completed years of service, a part year over six months counted as one, and the days served."""
    served = (leave - join).days + 1
    years = leave.year - join.year - ((leave.month, leave.day) < (join.month, join.day))
    anniversary = _add_years(join, years)
    months = (leave.year - anniversary.year) * 12 + leave.month - anniversary.month - (leave.day < anniversary.day)
    return years + (1 if months >= 6 else 0), served


def _add_years(d: dt.date, n: int) -> dt.date:
    try:
        return d.replace(year=d.year + n)
    except ValueError:  # 29 February
        return d.replace(year=d.year + n, day=28)


def full_final(
    ctx: Ctx, emp: Employee, *, carried_leave_days: Decimal = Z, notice_short_days: int = 0
) -> dict[str, Any]:
    """The settlement for someone who has left, before it is posted."""
    if emp.exit_date is None:
        raise InvalidState(f"{emp.code} has not left; record the exit first")
    sal = salary_on(ctx, emp.id, emp.exit_date)
    if sal is None:
        raise InvalidState(f"{emp.code} has no salary on file")
    day_basic = sal.basic / Decimal(26)
    notes: list[str] = []
    leave_days = Z
    if "earned" in ctx.config.hr.leave:
        bal = leave_balance(ctx, emp, "earned", emp.exit_date)
        leave_days = max(bal["left"], Z) + carried_leave_days
        if carried_leave_days:
            notes.append(f"{fmt_days(carried_leave_days)} days carried from earlier years, as per records")
    encash = rupees(leave_days * day_basic)
    years, served = service_years(emp.join_date, emp.exit_date)
    gratuity = Z
    if served >= GRATUITY_MIN_DAYS:
        gratuity = min(rupees(day_basic * 15 * years), GRATUITY_CAP)
        notes.append(f"gratuity for {years} years at 15 days' basic a year")
    else:
        notes.append(f"no gratuity: {served // 365} years {served % 365} days of service, under five years")
    notice = rupees(sal.gross / Decimal(30) * notice_short_days)
    loan = open_loan(ctx, emp.id)
    due = encash + gratuity - notice
    recovery = min(loan.balance, max(due, Z)) if loan else Z
    if loan and recovery < loan.balance:
        notes.append(f"{loan.number}: {loan.balance - recovery:,.0f} still to recover outside the settlement")
    if encash:
        notes.append("leave encashment is exempt from tax up to 25 lakh for non-government employees")
    if gratuity:
        notes.append("gratuity is exempt from tax up to 20 lakh")
    return {
        "employee": {"code": emp.code, "name": emp.name, "exit_date": emp.exit_date, "join_date": emp.join_date},
        "last_basic": sal.basic,
        "monthly_gross": sal.gross,
        "leave_days": leave_days,
        "leave_encashment": encash,
        "service_years": years,
        "service_days": served,
        "gratuity": gratuity,
        "notice_short_days": notice_short_days,
        "notice_recovery": notice,
        "loan": {"id": str(loan.id), "number": loan.number, "balance": loan.balance} if loan else None,
        "loan_recovery": recovery,
        "net": due - recovery,
        "notes": notes,
    }
