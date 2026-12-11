"""HR reads. Pay figures and tax identifiers only come back when ``pay`` is true, which the
API sets from the ``read:pay.*`` permissions (a plain ``read:*`` does not reach them)."""

from __future__ import annotations

import datetime as dt
import uuid
from collections import Counter
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select

from ...kernel.context import Ctx
from ...kernel.errors import NotFound
from ..ledger import service as gl
from . import service as hs
from .models import Employee, LeaveEntry, PayrollLine, PayrollRun

Z = Decimal("0")


def _mask(v: str | None) -> str | None:
    return None if not v else "•" * (len(v) - 4) + v[-4:]


def _names(ctx: Ctx, ids: set[uuid.UUID]) -> dict[uuid.UUID, Employee]:
    if not ids:
        return {}
    return {e.id: e for e in ctx.session.execute(select(Employee).where(Employee.id.in_(ids))).scalars()}


def _emp_row(ctx: Ctx, e: Employee, pay: bool, managers: dict[uuid.UUID, Employee]) -> dict[str, Any]:
    m = managers.get(e.manager_id) if e.manager_id else None
    row: dict[str, Any] = {
        "id": str(e.id),
        "code": e.code,
        "name": e.name,
        "email": e.email,
        "department": e.department,
        "designation": e.designation,
        "manager": {"code": m.code, "name": m.name} if m else None,
        "join_date": e.join_date,
        "exit_date": e.exit_date,
        "status": e.status,
        "state_code": e.state_code,
    }
    if pay:
        sal = hs.salary_on(ctx, e.id, ctx.today)
        if sal is None and e.join_date > ctx.today:
            sal = hs.salary_on(ctx, e.id, e.join_date)
        row["monthly_gross"] = sal.gross if sal else None
    return row


def list_employees(ctx: Ctx, *, status: str | None = None, pay: bool = False) -> list[dict[str, Any]]:
    q = select(Employee).order_by(Employee.code)
    if status:
        q = q.where(Employee.status == status)
    people = list(ctx.session.execute(q).scalars())
    managers = _names(ctx, {e.manager_id for e in people if e.manager_id})
    return [_emp_row(ctx, e, pay, managers) for e in people]


def employee_detail(ctx: Ctx, ref: uuid.UUID | str, *, pay: bool = False) -> dict[str, Any]:
    e = hs.employee(ctx, ref)
    managers = _names(ctx, {e.manager_id} if e.manager_id else set())
    out = _emp_row(ctx, e, pay, managers)
    out.update(
        {
            "gender": e.gender,
            "pf_member": e.pf_member,
            "esi_member": e.esi_member,
            "uan": e.uan if pay else _mask(e.uan),
            "pan": e.pan if pay else _mask(e.pan),
            "esic_no": e.esic_no if pay else _mask(e.esic_no),
            "exit_reason": e.exit_reason,
            "notes": e.notes,
        }
    )
    on = min(ctx.today, e.exit_date or ctx.today)
    if on < e.join_date:
        on = e.join_date
    out["leave_balances"] = {
        k: {"label": p.label, "paid": p.paid, **hs.leave_balance(ctx, e, k, on)}
        for k, p in ctx.config.hr.leave.items()
        if p.paid
    }
    out["leave"] = list_leave(ctx, employee=e.code, limit=20)
    if pay:
        out["salary_history"] = [
            {
                "effective_from": s.effective_from,
                "basic": s.basic,
                "hra": s.hra,
                "special": s.special,
                "other": s.other,
                "gross": s.gross,
                "reason": s.reason,
            }
            for s in reversed(hs.salary_history(ctx, e.id))
        ]
        out["payslips"] = [
            {"run": r.number, "month": hs.month_label(r.period), "status": r.status, **_line(ln)}
            for ln, r in ctx.session.execute(
                select(PayrollLine, PayrollRun)
                .join(PayrollRun, PayrollRun.id == PayrollLine.run_id)
                .where(PayrollLine.employee_id == e.id, PayrollRun.status != "cancelled")
                .order_by(PayrollRun.period.desc())
                .limit(12)
            ).all()
        ]
    return out


def list_leave(
    ctx: Ctx, *, status: str | None = None, employee: str | None = None, limit: int = 200
) -> list[dict[str, Any]]:
    q = select(LeaveEntry, Employee).join(Employee, Employee.id == LeaveEntry.employee_id)
    if status:
        q = q.where(LeaveEntry.status == status)
    if employee:
        q = q.where(Employee.code == employee)
    q = q.order_by(LeaveEntry.from_date.desc(), LeaveEntry.created_at.desc()).limit(limit)
    pols = ctx.config.hr.leave
    return [
        {
            "id": str(le.id),
            "employee": {"code": e.code, "name": e.name},
            "kind": le.kind,
            "label": pols[le.kind].label if le.kind in pols else le.kind,
            "paid": pols[le.kind].paid if le.kind in pols else True,
            "from_date": le.from_date,
            "to_date": le.to_date,
            "half_day": le.half_day,
            "days": le.days,
            "status": le.status,
            "reason": le.reason,
            "decided_by": le.decided_by,
            "decision_note": le.decision_note,
            "requested_at": le.created_at,
        }
        for le, e in ctx.session.execute(q).all()
    ]


def _line(ln: PayrollLine) -> dict[str, Any]:
    return {
        "days_in_month": ln.days_in_month,
        "payable_days": ln.payable_days,
        "lop_days": ln.lop_days,
        "basic": ln.basic,
        "hra": ln.hra,
        "special": ln.special,
        "other": ln.other,
        "gross": ln.gross,
        "pf_wage": ln.pf_wage,
        "pf_employee": ln.pf_employee,
        "esi_employee": ln.esi_employee,
        "pt": ln.pt,
        "tds": ln.tds,
        "deductions": ln.deductions,
        "net": ln.net,
        "pf_employer_eps": ln.pf_employer_eps,
        "pf_employer_epf": ln.pf_employer_epf,
        "pf_admin": ln.pf_admin,
        "esi_employer": ln.esi_employer,
        "employer": ln.employer,
        "notes": ln.notes,
    }


def _run_row(r: PayrollRun) -> dict[str, Any]:
    return {
        "id": str(r.id),
        "number": r.number,
        "period": r.period,
        "month": hs.month_label(r.period),
        "status": r.status,
        "people": len(r.lines),
        "gross": r.gross,
        "deductions": r.deductions,
        "net": r.net,
        "employer_cost": r.employer_cost,
        "total_cost": r.total_cost,
        "paid_on": r.paid_on,
        "created_by": r.created_by,
    }


def list_runs(ctx: Ctx, *, include_cancelled: bool = False) -> list[dict[str, Any]]:
    q = select(PayrollRun).order_by(PayrollRun.period.desc(), PayrollRun.created_at.desc())
    if not include_cancelled:
        q = q.where(PayrollRun.status != "cancelled")
    return [_run_row(r) for r in ctx.session.execute(q).scalars()]


def run_detail(ctx: Ctx, run_id: uuid.UUID) -> dict[str, Any]:
    r = ctx.session.get(PayrollRun, run_id)
    if r is None:
        raise NotFound("payroll run not found")
    people = _names(ctx, {ln.employee_id for ln in r.lines})
    prev = hs.last_posted_run(ctx, r.period)
    prev_lines: dict[uuid.UUID, Decimal] = {}
    if prev is not None:
        prev_lines = {ln.employee_id: ln.gross for ln in prev.lines}
    out = _run_row(r)
    out.update(
        {
            "notes": r.notes,
            "pay_by": hs.pay_date(ctx, r.period),
            "previous": {"number": prev.number, "gross": prev.gross} if prev else None,
            "change_pct": hs.change_pct(r.gross, prev.gross if prev else None),
            "journal_entry_id": str(r.journal_entry_id) if r.journal_entry_id else None,
            "paid_journal_id": str(r.paid_journal_id) if r.paid_journal_id else None,
            "lines": [
                {
                    "line_no": ln.line_no,
                    "employee": {
                        "code": people[ln.employee_id].code,
                        "name": people[ln.employee_id].name,
                        "department": people[ln.employee_id].department,
                    },
                    "previous_gross": prev_lines.get(ln.employee_id),
                    **_line(ln),
                }
                for ln in r.lines
            ],
            "totals": {
                k: sum((getattr(ln, k) for ln in r.lines), Z)
                for k in [
                    "basic",
                    "hra",
                    "special",
                    "other",
                    "gross",
                    "pf_employee",
                    "esi_employee",
                    "pt",
                    "tds",
                    "net",
                    "pf_employer_eps",
                    "pf_employer_epf",
                    "pf_admin",
                    "esi_employer",
                ]
            },
        }
    )
    return out


def statutory(ctx: Ctx) -> dict[str, Any]:
    rows = hs.dues(ctx)
    open_rows = [r for r in rows if r["status"] != "paid"]
    return {
        "as_of": ctx.today,
        "open": sum((r["left"] for r in open_rows), Z),
        "overdue": sum((r["left"] for r in open_rows if r["status"] == "overdue"), Z),
        "rows": rows,
    }


def payroll_check(ctx: Ctx) -> dict[str, Any]:
    """The payroll control accounts against what posted runs still owe."""
    if not hs.enabled(ctx):
        return {"enabled": False, "ok": True, "rows": []}
    m = ctx.config.coa.mapping
    keys = ["salary_payable", *hs.DUE_ACCOUNT.values()]
    bal = gl.balances(ctx, codes=[m[k] for k in keys])
    owed: dict[str, Decimal] = {k: Z for k in keys}
    owed["salary_payable"] = sum(
        (r.net for r in ctx.session.execute(select(PayrollRun).where(PayrollRun.status == "submitted")).scalars()),
        Z,
    )
    for d in hs.dues(ctx):
        owed[hs.DUE_ACCOUNT[d["kind"]]] += d["left"]
    rows = []
    for k in keys:
        ledger = -bal.get(m[k], Z)  # credit balances
        rows.append({"key": k, "account": m[k], "ledger": ledger, "owed": owed[k], "difference": ledger - owed[k]})
    return {"enabled": True, "ok": all(r["difference"] == 0 for r in rows), "rows": rows}


def overview(ctx: Ctx, *, pay: bool = False) -> dict[str, Any]:
    today = ctx.today
    ms = hs.month_start(today)
    people = list(ctx.session.execute(select(Employee)).scalars())
    active = [e for e in people if e.join_date <= today and (e.exit_date is None or e.exit_date >= today)]
    on_leave = ctx.session.execute(
        select(func.count()).where(
            LeaveEntry.status == "approved", LeaveEntry.from_date <= today, LeaveEntry.to_date >= today
        )
    ).scalar_one()
    pending = ctx.session.execute(select(func.count()).where(LeaveEntry.status == "requested")).scalar_one()
    out: dict[str, Any] = {
        "as_of": today,
        "enabled": hs.enabled(ctx),
        "headcount": len(active),
        "departments": dict(Counter(e.department or "Unassigned" for e in active).most_common()),
        "joining_this_month": sum(1 for e in people if ms <= e.join_date <= hs.month_end(today)),
        "leaving_this_month": sum(1 for e in people if e.exit_date and ms <= e.exit_date <= hs.month_end(today)),
        "on_leave_today": on_leave,
        "leave_pending": pending,
        "no_salary": [
            {"code": e.code, "name": e.name} for e in active if hs.salary_on(ctx, e.id, hs.month_end(today)) is None
        ],
    }
    if pay:
        runs = list_runs(ctx)
        month = due_month(today)
        cur = hs.run_for(ctx, month)
        out["latest_run"] = runs[0] if runs else None
        out["due_run"] = {
            "month": hs.month_label(month),
            "status": cur.status if cur else "not started",
            "number": cur.number if cur else None,
        }
        out["statutory"] = statutory(ctx)
        out["check"] = payroll_check(ctx)
    return out


def due_month(today: dt.date) -> dt.date:
    """The month whose payroll is the one to work on now."""
    ms = hs.month_start(today)
    return hs.prev_month(ms) if today.day < 20 else ms
