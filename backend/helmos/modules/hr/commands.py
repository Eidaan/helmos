"""HR and payroll commands.

Payroll lifecycle: draft -> submitted -> paid, or cancelled (a submitted run's entry is
reversed; a paid run cannot be cancelled). Ledger postings (account keys from the mapping):

* Submit: Dr salaries (gross) and Dr employer contributions (employer PF, admin charges,
  EDLI and employer ESI); Cr salaries payable (net pay), Cr PF, ESI, professional tax and
  TDS payables.
* Pay: Dr salaries payable, Cr bank.
* Statutory payment: Dr the payable, Cr bank.

Those payables are control accounts: manual journals cannot touch them.
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import ROUND_CEILING, Decimal
from typing import Any

from sqlalchemy import select

from ...kernel.base import utcnow
from ...kernel.commands import command
from ...kernel.context import Ctx
from ...kernel.errors import InvalidInput, InvalidState, NotFound
from ...kernel.numbering import next_number
from ..ledger import service as gl
from . import schemas as S
from . import service as hs
from .models import (
    Employee,
    EmployeeLoan,
    FullFinalSettlement,
    LeaveEntry,
    PayrollLine,
    PayrollRun,
    SalaryStructure,
    StatutoryPayment,
)

Z = Decimal("0")


def _acct(ctx: Ctx, key: str) -> str:
    return ctx.config.coa.mapping[key]


def _run(ctx: Ctx, run_id: uuid.UUID, *, lock: bool = False) -> PayrollRun:
    q = select(PayrollRun).where(PayrollRun.id == run_id)
    if lock:
        q = q.with_for_update()
    r = ctx.session.execute(q).scalar_one_or_none()
    if r is None:
        raise NotFound("payroll run not found")
    return r


def _leave(ctx: Ctx, leave_id: uuid.UUID) -> LeaveEntry:
    le = ctx.session.execute(select(LeaveEntry).where(LeaveEntry.id == leave_id).with_for_update()).scalar_one_or_none()
    if le is None:
        raise NotFound("leave request not found")
    return le


def _posted_through(ctx: Ctx) -> dt.date | None:
    """The last month with a submitted or paid run."""
    r = hs.last_posted_run(ctx, dt.date.max)
    return r.period if r else None


def _manager(ctx: Ctx, code: str | None) -> uuid.UUID | None:
    return hs.employee(ctx, code).id if code else None


def _cost_centre(ctx: Ctx, code: str | None) -> str | None:
    """A cost centre for someone's pay: it has to exist and be in use."""
    if not code:
        return None
    from ..gl.controlling import ensure_cost_centres
    from ..ledger.models import CostCentre

    ensure_cost_centres(ctx)
    cc = ctx.session.execute(select(CostCentre).where(CostCentre.code == code)).scalar_one_or_none()
    if cc is None:
        raise InvalidInput(f"unknown cost centre {code}")
    if not cc.is_active:
        raise InvalidInput(f"cost centre {code} is switched off")
    return cc.code


def _emp_out(e: Employee) -> dict[str, Any]:
    return {"id": str(e.id), "code": e.code, "name": e.name, "status": e.status}


def _salary_row(ctx: Ctx, e: Employee, on: dt.date, s: S.SalaryIn, reason: str) -> SalaryStructure:
    return SalaryStructure(
        tenant_id=ctx.tenant_id,
        employee_id=e.id,
        effective_from=on,
        basic=s.basic,
        hra=s.hra,
        special=s.special,
        other=s.other,
        reason=reason,
        created_by=ctx.actor.key,
    )


# ------------------------------------------------------------------ people


@command("hr.create_employee", stage="commit", doc_type="employee")
def create_employee(ctx: Ctx, inp: S.CreateEmployee) -> dict[str, Any]:
    """Add a person, with their starting salary if given."""
    hs.require_enabled(ctx)
    taken = lambda c: ctx.session.execute(select(Employee.id).where(Employee.code == c)).first()  # noqa: E731
    if inp.code:
        code = inp.code
        if taken(code):
            raise InvalidState(f"employee {code} already exists")
    else:
        # Skip numbers someone already used by typing a code by hand.
        code = next_number(ctx, "employee")
        for _ in range(500):
            if not taken(code):
                break
            code = next_number(ctx, "employee")
    state = inp.state_code or ctx.config.company.state_code
    e = Employee(
        tenant_id=ctx.tenant_id,
        code=code,
        name=inp.name,
        email=inp.email,
        department=inp.department,
        cost_centre=_cost_centre(ctx, inp.cost_centre),
        designation=inp.designation,
        manager_id=_manager(ctx, inp.manager_code),
        join_date=inp.join_date,
        state_code=state,
        gender=inp.gender,
        pan=inp.pan,
        uan=inp.uan,
        esic_no=inp.esic_no,
        pf_member=inp.pf_member,
        esi_member=inp.esi_member,
        notes=inp.notes,
        created_by=ctx.actor.key,
    )
    ctx.session.add(e)
    ctx.session.flush()
    if inp.salary is not None:
        ctx.session.add(_salary_row(ctx, e, hs.month_start(inp.join_date), inp.salary, "starting salary"))
        ctx.session.flush()
    out = _emp_out(e)
    out["state_code"] = state
    out["monthly_gross"] = (
        inp.salary.basic + inp.salary.hra + inp.salary.special + inp.salary.other if inp.salary else None
    )
    if state not in ctx.config.hr.professional_tax:
        out["note"] = f"no professional tax slabs for state {state}; none will be deducted"
    return out


@command("hr.update_employee", stage="commit", doc_type="employee")
def update_employee(ctx: Ctx, inp: S.UpdateEmployee) -> dict[str, Any]:
    """Change an employee's details."""
    hs.require_enabled(ctx)
    e = hs.employee_ref(ctx, inp.employee_id, inp.code, lock=True)
    changed = []
    for f in [
        "name",
        "email",
        "department",
        "designation",
        "state_code",
        "gender",
        "pan",
        "uan",
        "esic_no",
        "pf_member",
        "esi_member",
        "notes",
    ]:
        v = getattr(inp, f)
        if v is not None and v != getattr(e, f):
            setattr(e, f, v)
            changed.append(f)
    if inp.cost_centre is not None:
        cc = _cost_centre(ctx, inp.cost_centre or None)
        if cc != e.cost_centre:
            e.cost_centre = cc
            changed.append("cost_centre")
    if inp.manager_code is not None:
        mid = _manager(ctx, inp.manager_code)
        if mid == e.id:
            raise InvalidInput("someone cannot be their own manager")
        if mid != e.manager_id:
            e.manager_id = mid
            changed.append("manager")
    if not changed:
        raise InvalidInput("nothing to change")
    ctx.session.flush()
    return {**_emp_out(e), "changed": changed}


def _raise_vars(ctx: Ctx, inp: S.SetSalary) -> dict[str, Any]:
    e = hs.employee_ref(ctx, inp.employee_id, inp.code)
    cur = hs.salary_on(ctx, e.id, inp.effective_from - dt.timedelta(days=1))
    new = inp.basic + inp.hra + inp.special + inp.other
    return {"change_pct": hs.change_pct(new, cur.gross if cur else None), "monthly_gross": new}


def _raise_title(ctx: Ctx, inp: S.SetSalary) -> str:
    e = hs.employee_ref(ctx, inp.employee_id, inp.code)
    v = _raise_vars(ctx, inp)
    return f"Salary for {e.name} from {hs.month_label(inp.effective_from)}: {v['monthly_gross']:,.0f} a month"


@command(
    "hr.set_salary",
    stage="commit",
    doc_type="employee",
    rule_vars=_raise_vars,
    amount=lambda ctx, inp: inp.basic + inp.hra + inp.special + inp.other,
    title=_raise_title,
)
def set_salary(ctx: Ctx, inp: S.SetSalary) -> dict[str, Any]:
    """Set a new monthly salary from the first of a month."""
    hs.require_enabled(ctx)
    e = hs.employee_ref(ctx, inp.employee_id, inp.code, lock=True)
    if inp.effective_from.day != 1:
        raise InvalidInput("a salary change starts on the first of a month")
    if inp.effective_from < hs.month_start(e.join_date):
        raise InvalidInput(f"{e.code} joined on {e.join_date.isoformat()}")
    posted = _posted_through(ctx)
    if posted is not None and inp.effective_from <= posted:
        raise InvalidState(f"payroll is posted through {hs.month_label(posted)}; start the change from a later month")
    exists = ctx.session.execute(
        select(SalaryStructure.id).where(
            SalaryStructure.employee_id == e.id, SalaryStructure.effective_from == inp.effective_from
        )
    ).first()
    if exists:
        raise InvalidState(f"{e.code} already has a salary from {inp.effective_from.isoformat()}")
    v = _raise_vars(ctx, inp)
    ctx.session.add(_salary_row(ctx, e, inp.effective_from, inp, inp.reason))
    ctx.session.flush()
    return {**_emp_out(e), "effective_from": inp.effective_from, **v}


@command("hr.exit_employee", stage="commit", effect="destructive", doc_type="employee")
def exit_employee(ctx: Ctx, inp: S.ExitEmployee) -> dict[str, Any]:
    """Record that someone leaves. Pay for their last month is prorated to the exit date."""
    hs.require_enabled(ctx)
    e = hs.employee_ref(ctx, inp.employee_id, inp.code, lock=True)
    if e.status == "exited":
        raise InvalidState(f"{e.code} has already left")
    if inp.exit_date < e.join_date:
        raise InvalidInput("the exit date is before the joining date")
    posted = _posted_through(ctx)
    if posted is not None and inp.exit_date < hs.month_end(posted):
        raise InvalidState(f"payroll is posted through {hs.month_label(posted)}; the exit date has to be later")
    e.exit_date = inp.exit_date
    e.exit_reason = inp.reason
    e.status = "exited"
    for le in ctx.session.execute(
        select(LeaveEntry).where(
            LeaveEntry.employee_id == e.id,
            LeaveEntry.status == "requested",
            LeaveEntry.from_date > inp.exit_date,
        )
    ).scalars():
        le.status = "cancelled"
        le.decision_note = "employee left"
    ctx.session.flush()
    return {**_emp_out(e), "exit_date": e.exit_date}


# ------------------------------------------------------------------ leave


@command("hr.request_leave", stage="draft", doc_type="leave")
def request_leave(ctx: Ctx, inp: S.RequestLeave) -> dict[str, Any]:
    """Ask for leave. Paid leave cannot go past what is left for the year."""
    hs.require_enabled(ctx)
    e = hs.employee_ref(ctx, inp.employee_id, inp.code)
    pol = ctx.config.hr.leave.get(inp.kind)
    if pol is None:
        raise InvalidInput(f"unknown leave kind {inp.kind}; the policy has {', '.join(ctx.config.hr.leave)}")
    days = hs.leave_days(inp.from_date, inp.to_date, inp.half_day)
    if inp.from_date < e.join_date or (e.exit_date and inp.to_date > e.exit_date):
        raise InvalidInput(f"{e.code} is not employed for all of those dates")
    _fy0, fy1 = hs.fy_bounds(ctx, inp.from_date)
    if inp.to_date > fy1:
        raise InvalidInput(f"split the leave at the year end ({fy1.isoformat()})")
    clash = (
        ctx.session.execute(
            select(LeaveEntry).where(
                LeaveEntry.employee_id == e.id,
                LeaveEntry.status.in_(("requested", "approved")),
                LeaveEntry.from_date <= inp.to_date,
                LeaveEntry.to_date >= inp.from_date,
            )
        )
        .scalars()
        .first()
    )
    if clash is not None:
        raise InvalidState(
            f"{e.code} already has {clash.kind} leave {clash.status} from {clash.from_date.isoformat()} "
            f"to {clash.to_date.isoformat()}"
        )
    bal = hs.leave_balance(ctx, e, inp.kind, inp.from_date)
    if pol.paid and days > bal["left"] - bal["pending"]:
        raise InvalidState(
            f"{e.code} has {hs.fmt_days(bal['left'] - bal['pending'])} days of {pol.label.lower()} left "
            f"(after pending requests); ask for unpaid leave for the rest"
        )
    le = LeaveEntry(
        tenant_id=ctx.tenant_id,
        employee_id=e.id,
        kind=inp.kind,
        from_date=inp.from_date,
        to_date=inp.to_date,
        half_day=inp.half_day,
        days=days,
        reason=inp.reason,
        created_by=ctx.actor.key,
    )
    ctx.session.add(le)
    ctx.session.flush()
    return {"id": str(le.id), "employee": e.code, "kind": le.kind, "days": days, "status": le.status}


def _payroll_closed(ctx: Ctx, le: LeaveEntry) -> None:
    """Unpaid leave changes pay, so it cannot move in a month whose payroll is posted."""
    if le.kind not in hs.unpaid_kinds(ctx.config.hr):
        return
    posted = _posted_through(ctx)
    if posted is not None and le.from_date <= hs.month_end(posted):
        raise InvalidState(f"payroll for {hs.month_label(posted)} is posted; this unpaid leave would change it")


@command("hr.decide_leave", stage="commit", doc_type="leave")
def decide_leave(ctx: Ctx, inp: S.DecideLeave) -> dict[str, Any]:
    """Approve or reject a leave request."""
    hs.require_enabled(ctx)
    le = _leave(ctx, inp.leave_id)
    if le.status != "requested":
        raise InvalidState(f"the request is already {le.status}")
    if inp.approve:
        _payroll_closed(ctx, le)
    le.status = "approved" if inp.approve else "rejected"
    le.decided_by = ctx.actor.key
    le.decided_at = utcnow()
    le.decision_note = inp.note
    ctx.session.flush()
    return {"id": str(le.id), "status": le.status, "days": le.days}


@command("hr.cancel_leave", stage="commit", doc_type="leave")
def cancel_leave(ctx: Ctx, inp: S.LeaveRef) -> dict[str, Any]:
    """Withdraw a leave request or approved leave that has not been paid out yet."""
    hs.require_enabled(ctx)
    le = _leave(ctx, inp.leave_id)
    if le.status not in ("requested", "approved"):
        raise InvalidState(f"the request is already {le.status}")
    if le.status == "approved":
        _payroll_closed(ctx, le)
    le.status = "cancelled"
    ctx.session.flush()
    return {"id": str(le.id), "status": le.status}


# ------------------------------------------------------------------ payroll


def _fill(ctx: Ctx, run: PayrollRun) -> list[dict[str, Any]]:
    """Calculate every line of a draft run; returns the people left out and why."""
    run.lines.clear()
    ctx.session.flush()
    skipped: list[dict[str, Any]] = []
    people = ctx.session.execute(select(Employee).order_by(Employee.code)).scalars()
    n = 0
    for e in people:
        if not hs.worked_in(e, run.period):
            continue
        sal = hs.salary_on(ctx, e.id, hs.month_end(run.period))
        if sal is None:
            skipped.append({"code": e.code, "name": e.name, "reason": "no salary set"})
            continue
        c = hs.compute(ctx, e, run.period, sal)
        n += 1
        line = c.as_line()
        run.lines.append(PayrollLine(tenant_id=ctx.tenant_id, line_no=n, employee_id=e.id, **line))
    run.gross = sum((ln.gross for ln in run.lines), Z)
    run.deductions = sum((ln.deductions for ln in run.lines), Z)
    run.net = sum((ln.net for ln in run.lines), Z)
    run.employer_cost = sum((ln.employer for ln in run.lines), Z)
    ctx.session.flush()
    return skipped


def _run_out(run: PayrollRun, **extra: Any) -> dict[str, Any]:
    return {
        "id": str(run.id),
        "number": run.number,
        "period": run.period,
        "month": hs.month_label(run.period),
        "status": run.status,
        "people": len(run.lines),
        "gross": run.gross,
        "deductions": run.deductions,
        "net": run.net,
        "employer_cost": run.employer_cost,
        **extra,
    }


@command("hr.create_payroll_run", stage="draft", doc_type="payroll_run")
def create_payroll_run(ctx: Ctx, inp: S.CreatePayrollRun) -> dict[str, Any]:
    """Calculate a month's payroll as a draft. Running it again on a draft recalculates it."""
    hs.require_enabled(ctx)
    period = hs.month_start(inp.period)
    if period > hs.month_start(ctx.today):
        raise InvalidInput("payroll cannot be prepared for a future month")
    run = hs.run_for(ctx, period)
    if run is not None and run.status != "draft":
        raise InvalidState(f"{run.number} for {hs.month_label(period)} is already {run.status}")
    later = ctx.session.execute(
        select(PayrollRun.number).where(PayrollRun.status.in_(hs.POSTED), PayrollRun.period > period)
    ).first()
    if later:
        raise InvalidState(f"{later[0]} for a later month is already posted")
    if run is None:
        run = PayrollRun(
            tenant_id=ctx.tenant_id,
            number=next_number(ctx, "payroll_run", hs.month_end(period)),
            period=period,
            notes=inp.notes,
            created_by=ctx.actor.key,
        )
        ctx.session.add(run)
        ctx.session.flush()
    elif inp.notes:
        run.notes = inp.notes
    skipped = _fill(ctx, run)
    if not run.lines:
        raise InvalidState(f"nobody with a salary worked in {hs.month_label(period)}")
    prev = hs.last_posted_run(ctx, period)
    return _run_out(
        run,
        skipped=skipped,
        change_pct=hs.change_pct(run.gross, prev.gross if prev else None),
        previous=prev.number if prev else None,
    )


def _submit_vars(ctx: Ctx, inp: S.PayrollRef) -> dict[str, Any]:
    run = _run(ctx, inp.run_id)
    prev = hs.last_posted_run(ctx, run.period)
    return {"change_pct": hs.change_pct(run.gross, prev.gross if prev else None), "people": len(run.lines)}


def _submit_title(ctx: Ctx, inp: S.PayrollRef) -> str:
    run = _run(ctx, inp.run_id)
    return f"Post {run.number}: {hs.month_label(run.period)} payroll, {len(run.lines)} people, net {run.net:,.0f}"


@command(
    "hr.submit_payroll_run",
    stage="commit",
    doc_type="payroll_run",
    rule_vars=_submit_vars,
    amount=lambda ctx, inp: _run(ctx, inp.run_id).total_cost,
    title=_submit_title,
)
def submit_payroll_run(ctx: Ctx, inp: S.PayrollRef) -> dict[str, Any]:
    """Post a draft payroll to the ledger: the salary cost and what is owed to staff and
    the authorities."""
    hs.require_enabled(ctx)
    run = _run(ctx, inp.run_id, lock=True)
    if run.status != "draft":
        raise InvalidState(f"{run.number} is {run.status}")
    earlier = ctx.session.execute(
        select(PayrollRun.number).where(PayrollRun.status == "draft", PayrollRun.period < run.period)
    ).first()
    if earlier:
        raise InvalidState(f"post {earlier[0]} for the earlier month first")

    def total(*parts: str) -> Decimal:
        return sum((getattr(ln, p) for ln in run.lines for p in parts), Z)

    pf = total(*hs.DUE_PARTS["pf"])
    # Each person's pay is charged to their cost centre, so the P&L by centre carries payroll.
    by_cc: dict[str | None, list[Decimal]] = {}
    for ln in run.lines:
        g = by_cc.setdefault(ln.cost_centre, [Z, Z])
        g[0] += ln.gross
        g[1] += ln.employer
    lines = [
        *(gl.Line(_acct(ctx, "salaries"), debit=g[0], cost_centre=cc) for cc, g in sorted(by_cc.items(), key=_cc_key)),
        *(
            gl.Line(_acct(ctx, "employer_contributions"), debit=g[1], cost_centre=cc)
            for cc, g in sorted(by_cc.items(), key=_cc_key)
        ),
        gl.Line(_acct(ctx, "salary_payable"), credit=run.net),
        gl.Line(_acct(ctx, "employee_advances"), credit=total("loan_recovery")),
        gl.Line(_acct(ctx, "pf_payable"), credit=pf),
        gl.Line(_acct(ctx, "esi_payable"), credit=total(*hs.DUE_PARTS["esi"])),
        gl.Line(_acct(ctx, "pt_payable"), credit=total("pt")),
        gl.Line(_acct(ctx, "tds_salary_payable"), credit=total("tds")),
    ]
    je = gl.post(
        ctx,
        on=hs.month_end(run.period),
        memo=f"Payroll {run.number} for {hs.month_label(run.period)}",
        lines=lines,
        source_type="payroll_run",
        source_id=str(run.id),
    )
    run.journal_entry_id = je.id
    run.status = "submitted"
    _apply_recoveries(ctx, run, +1)
    ctx.session.flush()
    return _run_out(run, journal_entry=je.number, pay_by=hs.pay_date(ctx, run.period))


def _cc_key(item: tuple[str | None, list[Decimal]]) -> str:
    return item[0] or ""


def _apply_recoveries(ctx: Ctx, run: PayrollRun, sign: int) -> None:
    """Advance instalments in a run reduce what is left on each advance; cancelling puts them back."""
    for ln in run.lines:
        if not ln.loan_id or not ln.loan_recovery:
            continue
        loan = ctx.session.execute(
            select(EmployeeLoan).where(EmployeeLoan.id == ln.loan_id).with_for_update()
        ).scalar_one()
        loan.recovered += sign * ln.loan_recovery
        loan.status = "closed" if loan.recovered >= loan.amount else "open"


def _pay_title(ctx: Ctx, inp: S.PayPayrollRun) -> str:
    run = _run(ctx, inp.run_id)
    return f"Pay salaries for {hs.month_label(run.period)}: {run.net:,.0f} to {len(run.lines)} people"


@command(
    "hr.pay_payroll_run",
    stage="commit",
    doc_type="payroll_run",
    amount=lambda ctx, inp: _run(ctx, inp.run_id).net,
    title=_pay_title,
)
def pay_payroll_run(ctx: Ctx, inp: S.PayPayrollRun) -> dict[str, Any]:
    """Record that net salaries went out from the bank."""
    hs.require_enabled(ctx)
    run = _run(ctx, inp.run_id, lock=True)
    if run.status != "submitted":
        raise InvalidState(f"{run.number} is {run.status}; submit it before paying")
    on = inp.paid_on or ctx.today
    if on > ctx.today:
        raise InvalidInput("payments cannot be booked in the future")
    if on < hs.month_end(run.period):
        raise InvalidInput(f"salaries for {hs.month_label(run.period)} are paid after the month ends")
    je = gl.post(
        ctx,
        on=on,
        memo=f"Salaries paid, {run.number}",
        lines=[
            gl.Line(_acct(ctx, "salary_payable"), debit=run.net),
            gl.Line(_acct(ctx, "bank"), credit=run.net),
        ],
        source_type="payroll_run",
        source_id=str(run.id),
    )
    run.paid_journal_id = je.id
    run.paid_on = on
    run.status = "paid"
    ctx.session.flush()
    return _run_out(run, journal_entry=je.number, paid_on=on)


@command("hr.cancel_payroll_run", stage="commit", effect="destructive", doc_type="payroll_run")
def cancel_payroll_run(ctx: Ctx, inp: S.CancelPayrollRun) -> dict[str, Any]:
    """Cancel a draft, or a submitted run that is not paid (its entry is reversed)."""
    hs.require_enabled(ctx)
    run = _run(ctx, inp.run_id, lock=True)
    if run.status == "paid":
        raise InvalidState(f"{run.number} is paid; it cannot be cancelled")
    if run.status == "cancelled":
        raise InvalidState(f"{run.number} is already cancelled")
    if run.status == "submitted":
        later = ctx.session.execute(
            select(PayrollRun.number).where(PayrollRun.status.in_(hs.POSTED), PayrollRun.period > run.period)
        ).first()
        if later:
            raise InvalidState(f"{later[0]} for a later month is posted; cancel that first")
        paid = ctx.session.execute(select(StatutoryPayment.kind).where(StatutoryPayment.period == run.period)).first()
        if paid:
            raise InvalidState(f"{hs.DUE_LABEL[paid[0]]} for this month is already paid")
        assert run.journal_entry_id is not None
        gl.reverse(ctx, run.journal_entry_id, on=ctx.today, memo=f"Cancel {run.number}: {inp.reason}")
        _apply_recoveries(ctx, run, -1)
    run.status = "cancelled"
    run.notes = (run.notes + "\n" if run.notes else "") + f"Cancelled: {inp.reason}"
    ctx.session.flush()
    return {"id": str(run.id), "number": run.number, "status": run.status}


@command(
    "hr.pay_statutory",
    stage="commit",
    doc_type="payroll_run",
    amount=lambda ctx, inp: inp.amount,
    title=lambda ctx, inp: f"Pay {hs.DUE_LABEL[inp.kind]} for {hs.month_label(inp.period)}: {inp.amount:,.0f}",
)
def pay_statutory(ctx: Ctx, inp: S.PayStatutory) -> dict[str, Any]:
    """Record a PF, ESI, professional tax or TDS payment against a month's payroll."""
    hs.require_enabled(ctx)
    period = hs.month_start(inp.period)
    due = next((d for d in hs.dues(ctx) if d["kind"] == inp.kind and d["period"] == period), None)
    if due is None:
        raise InvalidState(f"nothing is owed for {hs.DUE_LABEL[inp.kind]} in {hs.month_label(period)}")
    if inp.amount > due["left"]:
        raise InvalidInput(f"only {due['left']} is left to pay for {hs.DUE_LABEL[inp.kind]} in {due['month']}")
    on = inp.paid_on or ctx.today
    if on > ctx.today:
        raise InvalidInput("payments cannot be booked in the future")
    if on <= hs.month_end(period):
        raise InvalidInput(f"dues for {due['month']} are paid after that month ends")
    je = gl.post(
        ctx,
        on=on,
        memo=f"{hs.DUE_LABEL[inp.kind]} for {due['month']}" + (f", {inp.reference}" if inp.reference else ""),
        lines=[
            gl.Line(_acct(ctx, hs.DUE_ACCOUNT[inp.kind]), debit=inp.amount),
            gl.Line(_acct(ctx, "bank"), credit=inp.amount),
        ],
        source_type="statutory_payment",
        source_id=f"{inp.kind}:{period.isoformat()}",
    )
    ctx.session.add(
        StatutoryPayment(
            tenant_id=ctx.tenant_id,
            kind=inp.kind,
            period=period,
            amount=inp.amount,
            paid_on=on,
            reference=inp.reference,
            journal_entry_id=je.id,
            created_by=ctx.actor.key,
        )
    )
    ctx.session.flush()
    left = due["left"] - inp.amount
    return {"kind": inp.kind, "month": due["month"], "paid": inp.amount, "left": left, "journal_entry": je.number}


# ------------------------------------------------------------------ advances


def _advance_title(ctx: Ctx, inp: S.GiveAdvance) -> str:
    e = hs.employee_ref(ctx, inp.employee_id, inp.code)
    return f"{inp.kind.capitalize()} of {inp.amount:,.0f} to {e.name}, {inp.emi:,.0f} a month"


@command(
    "hr.give_advance",
    stage="commit",
    doc_type="employee_loan",
    amount=lambda ctx, inp: inp.amount,
    title=_advance_title,
)
def give_advance(ctx: Ctx, inp: S.GiveAdvance) -> dict[str, Any]:
    """Pay an employee a salary advance or loan from the bank, recovered from payroll by
    a fixed monthly instalment."""
    hs.require_enabled(ctx)
    e = hs.employee_ref(ctx, inp.employee_id, inp.code, lock=True)
    if e.status != "active":
        raise InvalidState(f"{e.code} has left; advances go only to people on the payroll")
    on = inp.given_on or ctx.today
    if on > ctx.today:
        raise InvalidInput("an advance cannot be booked in the future")
    if on < e.join_date:
        raise InvalidInput(f"{e.code} joined on {e.join_date.isoformat()}")
    have = hs.open_loan(ctx, e.id)
    if have is not None:
        raise InvalidState(f"{e.code} already has {have.number} with {have.balance:,.0f} to recover; close it first")
    if inp.emi > inp.amount:
        raise InvalidInput("the monthly instalment is more than the advance")
    start = hs.month_start(inp.start_period or on)
    if start < hs.month_start(on):
        raise InvalidInput("recovery cannot start before the month the advance is given")
    posted = _posted_through(ctx)
    if posted is not None and start <= posted:
        raise InvalidState(f"payroll is posted through {hs.month_label(posted)}; start recovery from a later month")
    sal = hs.salary_on(ctx, e.id, hs.month_end(start))
    if sal is not None and inp.emi > sal.gross / 2:
        raise InvalidInput(
            f"an instalment above half of {e.code}'s monthly gross ({sal.gross / 2:,.0f}) leaves too little pay"
        )
    loan = EmployeeLoan(
        tenant_id=ctx.tenant_id,
        number=next_number(ctx, "employee_loan", on),
        employee_id=e.id,
        kind=inp.kind,
        amount=inp.amount,
        emi=inp.emi,
        given_on=on,
        start_period=start,
        reason=inp.reason,
        created_by=ctx.actor.key,
    )
    ctx.session.add(loan)
    ctx.session.flush()
    je = gl.post(
        ctx,
        on=on,
        memo=f"{inp.kind.capitalize()} {loan.number} to {e.name}: {inp.reason}",
        lines=[
            gl.Line(_acct(ctx, "employee_advances"), debit=inp.amount, note=e.code),
            gl.Line(_acct(ctx, "bank"), credit=inp.amount),
        ],
        source_type="employee_loan",
        source_id=str(loan.id),
    )
    loan.journal_entry_id = je.id
    ctx.session.flush()
    months = (inp.amount / inp.emi).to_integral_value(rounding=ROUND_CEILING)
    return {
        **_loan_out(loan),
        "employee": _emp_out(e),
        "journal_entry": je.number,
        "months": int(months),
    }


def _loan_out(loan: EmployeeLoan) -> dict[str, Any]:
    return {
        "id": str(loan.id),
        "number": loan.number,
        "kind": loan.kind,
        "amount": loan.amount,
        "emi": loan.emi,
        "start_period": loan.start_period,
        "recovered": loan.recovered,
        "balance": loan.balance,
        "status": loan.status,
    }


@command("hr.cancel_advance", stage="commit", effect="destructive", doc_type="employee_loan")
def cancel_advance(ctx: Ctx, inp: S.CancelAdvance) -> dict[str, Any]:
    """Cancel an advance booked in error, before any of it is recovered; its entry is reversed."""
    hs.require_enabled(ctx)
    loan = ctx.session.execute(
        select(EmployeeLoan).where(EmployeeLoan.id == inp.loan_id).with_for_update()
    ).scalar_one_or_none()
    if loan is None:
        raise NotFound("advance not found")
    if loan.status != "open":
        raise InvalidState(f"{loan.number} is {loan.status}")
    in_draft = ctx.session.execute(
        select(PayrollRun.number)
        .join(PayrollLine, PayrollLine.run_id == PayrollRun.id)
        .where(PayrollLine.loan_id == loan.id, PayrollRun.status != "cancelled")
    ).first()
    if loan.recovered or in_draft:
        raise InvalidState(f"{loan.number} is already being recovered in {in_draft[0] if in_draft else 'payroll'}")
    assert loan.journal_entry_id is not None
    gl.reverse(ctx, loan.journal_entry_id, on=ctx.today, memo=f"Cancel {loan.number}: {inp.reason}")
    loan.status = "cancelled"
    loan.reason = (loan.reason + "\n" if loan.reason else "") + f"Cancelled: {inp.reason}"
    ctx.session.flush()
    return _loan_out(loan)


# ------------------------------------------------------------------ full and final settlement


def _ff_vars(ctx: Ctx, inp: S.SettleFullFinal) -> dict[str, Any]:
    e = hs.employee_ref(ctx, inp.employee_id, inp.code)
    calc = hs.full_final(ctx, e, carried_leave_days=inp.carried_leave_days, notice_short_days=inp.notice_short_days)
    return {"net": calc["net"], "gratuity": calc["gratuity"]}


def _ff_title(ctx: Ctx, inp: S.SettleFullFinal) -> str:
    e = hs.employee_ref(ctx, inp.employee_id, inp.code)
    return f"Full and final settlement for {e.name}: {_ff_vars(ctx, inp)['net']:,.0f}"


@command(
    "hr.settle_full_final",
    stage="commit",
    doc_type="full_final",
    rule_vars=_ff_vars,
    amount=lambda ctx, inp: _ff_vars(ctx, inp)["net"],
    title=_ff_title,
)
def settle_full_final(ctx: Ctx, inp: S.SettleFullFinal) -> dict[str, Any]:
    """Post a leaver's full and final settlement once their last month's payroll is posted:
    leave encashment and gratuity are expensed, notice pay short and any advance left are
    recovered, and the rest is owed to them until it is paid."""
    hs.require_enabled(ctx)
    e = hs.employee_ref(ctx, inp.employee_id, inp.code, lock=True)
    if e.status != "exited" or e.exit_date is None:
        raise InvalidState(f"{e.code} has not left; record the exit first")
    done = ctx.session.execute(
        select(FullFinalSettlement.number).where(FullFinalSettlement.employee_id == e.id)
    ).first()
    if done:
        raise InvalidState(f"{e.code} is already settled in {done[0]}")
    last = hs.run_for(ctx, hs.month_start(e.exit_date))
    if last is None or last.status not in hs.POSTED:
        raise InvalidState(
            f"post the payroll for {hs.month_label(e.exit_date)} first; it pays {e.code}'s last month's salary"
        )
    on = inp.date or ctx.today
    if on > ctx.today:
        raise InvalidInput("a settlement cannot be booked in the future")
    if on < e.exit_date:
        raise InvalidInput(f"{e.code} left on {e.exit_date.isoformat()}; settle on or after that")
    calc = hs.full_final(ctx, e, carried_leave_days=inp.carried_leave_days, notice_short_days=inp.notice_short_days)
    if calc["net"] < 0:
        raise InvalidState(f"{e.code} owes {-calc['net']:,.0f} after the notice recovery; collect it before settling")
    ff = FullFinalSettlement(
        tenant_id=ctx.tenant_id,
        number=next_number(ctx, "full_final", on),
        employee_id=e.id,
        date=on,
        last_basic=calc["last_basic"],
        leave_days=calc["leave_days"],
        leave_encashment=calc["leave_encashment"],
        service_years=calc["service_years"],
        gratuity=calc["gratuity"],
        notice_short_days=inp.notice_short_days,
        notice_recovery=calc["notice_recovery"],
        loan_id=uuid.UUID(calc["loan"]["id"]) if calc["loan"] and calc["loan_recovery"] else None,
        loan_recovery=calc["loan_recovery"],
        net=calc["net"],
        notes="; ".join(calc["notes"]) + (f"; {inp.notes}" if inp.notes else ""),
        created_by=ctx.actor.key,
    )
    ctx.session.add(ff)
    ctx.session.flush()
    cc = e.cost_centre
    je = gl.post(
        ctx,
        on=on,
        memo=f"Full and final settlement {ff.number} for {e.name}",
        lines=[
            gl.Line(_acct(ctx, "gratuity"), debit=ff.leave_encashment, note="leave encashment", cost_centre=cc),
            gl.Line(_acct(ctx, "gratuity"), debit=ff.gratuity, note="gratuity", cost_centre=cc),
            gl.Line(_acct(ctx, "salaries"), credit=ff.notice_recovery, note="notice pay short", cost_centre=cc),
            gl.Line(_acct(ctx, "employee_advances"), credit=ff.loan_recovery, note=e.code),
            gl.Line(_acct(ctx, "salary_payable"), credit=ff.net, note=f"{e.code} full and final"),
        ],
        source_type="full_final",
        source_id=str(ff.id),
    )
    ff.journal_entry_id = je.id
    if ff.loan_id and ff.loan_recovery:
        loan = ctx.session.execute(
            select(EmployeeLoan).where(EmployeeLoan.id == ff.loan_id).with_for_update()
        ).scalar_one()
        loan.recovered += ff.loan_recovery
        loan.status = "closed" if loan.recovered >= loan.amount else "open"
    if ff.net == 0:
        ff.status = "paid"
        ff.paid_on = on
    ctx.session.flush()
    return {**_ff_out(ff), "employee": _emp_out(e), "journal_entry": je.number}


def _ff_out(ff: FullFinalSettlement) -> dict[str, Any]:
    return {
        "id": str(ff.id),
        "number": ff.number,
        "date": ff.date,
        "status": ff.status,
        "leave_encashment": ff.leave_encashment,
        "gratuity": ff.gratuity,
        "notice_recovery": ff.notice_recovery,
        "loan_recovery": ff.loan_recovery,
        "net": ff.net,
        "paid_on": ff.paid_on,
    }


def _ff(ctx: Ctx, ff_id: uuid.UUID) -> FullFinalSettlement:
    ff = ctx.session.execute(
        select(FullFinalSettlement).where(FullFinalSettlement.id == ff_id).with_for_update()
    ).scalar_one_or_none()
    if ff is None:
        raise NotFound("settlement not found")
    return ff


@command(
    "hr.pay_full_final",
    stage="commit",
    doc_type="full_final",
    amount=lambda ctx, inp: _ff(ctx, inp.settlement_id).net,
    title=lambda ctx, inp: f"Pay full and final settlement {_ff(ctx, inp.settlement_id).number}",
)
def pay_full_final(ctx: Ctx, inp: S.PayFullFinal) -> dict[str, Any]:
    """Record that a settlement went out from the bank."""
    hs.require_enabled(ctx)
    ff = _ff(ctx, inp.settlement_id)
    if ff.status != "settled":
        raise InvalidState(f"{ff.number} is {ff.status}")
    on = inp.paid_on or ctx.today
    if on > ctx.today:
        raise InvalidInput("payments cannot be booked in the future")
    if on < ff.date:
        raise InvalidInput(f"{ff.number} was settled on {ff.date.isoformat()}")
    je = gl.post(
        ctx,
        on=on,
        memo=f"Full and final settlement paid, {ff.number}" + (f", {inp.reference}" if inp.reference else ""),
        lines=[gl.Line(_acct(ctx, "salary_payable"), debit=ff.net), gl.Line(_acct(ctx, "bank"), credit=ff.net)],
        source_type="full_final",
        source_id=str(ff.id),
    )
    ff.paid_journal_id = je.id
    ff.paid_on = on
    ff.status = "paid"
    ctx.session.flush()
    return {**_ff_out(ff), "journal_entry": je.number}
