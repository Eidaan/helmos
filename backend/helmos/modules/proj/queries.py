"""Project reads. ``pay`` says whether the reader may see costs, cost rates and margins."""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select

from ...kernel.context import Ctx
from ..hr.models import Employee
from ..o2c.models import Customer, Item
from . import service as ps
from .models import Milestone, Project, TimeEntry

Z = Decimal("0")


def _names(ctx: Ctx, ids: set[uuid.UUID | None]) -> dict[uuid.UUID, Employee]:
    ids = {i for i in ids if i}
    if not ids:
        return {}
    return {e.id: e for e in ctx.session.execute(select(Employee).where(Employee.id.in_(ids))).scalars()}


def _emp(e: Employee | None) -> dict[str, str] | None:
    return {"code": e.code, "name": e.name} if e else None


def _customer(ctx: Ctx, cid: uuid.UUID | None) -> dict[str, str] | None:
    if cid is None:
        return None
    c = ctx.session.get(Customer, cid)
    return {"id": str(c.id), "code": c.code, "name": c.name} if c else None


def _row(ctx: Ctx, p: Project, people: dict[uuid.UUID, Employee], *, pay: bool) -> dict[str, Any]:
    s = ps.summary(ctx, p, pay=pay)
    late = [m for m in p.milestones if m.status == "open" and m.due_date and m.due_date < ctx.today]
    row = {
        "id": str(p.id),
        "code": p.code,
        "name": p.name,
        "customer": _customer(ctx, p.customer_id),
        "billing": p.billing,
        "status": p.status,
        "start_date": p.start_date,
        "end_date": p.end_date,
        "overdue": p.status == "active" and p.end_date is not None and p.end_date < ctx.today,
        "manager": _emp(people.get(p.manager_id)) if p.manager_id else None,
        "contract_value": p.contract_value if p.billing == "fixed" else None,
        "budget_hours": p.budget_hours,
        "late_milestones": len(late),
        **{k: s[k] for k in ("hours", "hours_waiting", "billed", "unbilled", "budget_hours_used_pct", "contract_left")},
    }
    if pay:
        row["budget_cost"] = p.budget_cost
        for k in ("cost", "margin", "margin_pct", "budget_cost_used_pct"):
            row[k] = s[k]
    return row


def list_projects(ctx: Ctx, *, status: str | None = None, pay: bool) -> list[dict[str, Any]]:
    q = select(Project).order_by(Project.code)
    if status == "open":
        q = q.where(Project.status.in_(ps.OPEN))
    elif status:
        q = q.where(Project.status == status)
    rows = list(ctx.session.execute(q).scalars())
    people = _names(ctx, {p.manager_id for p in rows})
    return [_row(ctx, p, people, pay=pay) for p in rows]


def _entry(
    te: TimeEntry, people: dict[uuid.UUID, Employee], live: dict[uuid.UUID, Any], *, pay: bool
) -> dict[str, Any]:
    inv = live.get(te.invoice_id) if te.invoice_id else None
    out = {
        "id": str(te.id),
        "date": te.date,
        "employee": _emp(people.get(te.employee_id)),
        "hours": te.hours,
        "task": te.task,
        "billable": te.billable,
        "bill_rate": te.bill_rate,
        "value": te.value if te.billable else Z,
        "status": te.status,
        "written_off": te.written_off,
        "decision_note": te.decision_note,
        "invoice": {"id": str(inv.id), "number": inv.number, "status": inv.status} if inv else None,
    }
    if pay:
        out["cost_rate"] = te.cost_rate
        out["cost"] = ps.money(te.hours * te.cost_rate) if te.cost_rate is not None else None
    return out


def project_detail(ctx: Ctx, code: str, *, pay: bool) -> dict[str, Any]:
    p = ps.project(ctx, code)
    ts = ps.entries(ctx, p)
    xs = ps.expenses(ctx, p)
    people = _names(ctx, {p.manager_id, *(m.employee_id for m in p.members), *(t.employee_id for t in ts)})
    live = ps.live_invoices(ctx, [r.invoice_id for r in [*ts, *xs, *p.milestones]])
    s = ps.summary(ctx, p, pay=pay)
    d = _row(ctx, p, people, pay=pay)
    item = ctx.session.get(Item, p.item_id) if p.item_id else None
    hours_by: dict[uuid.UUID, Decimal] = {}
    for t in ts:
        if t.status == "approved":
            hours_by[t.employee_id] = hours_by.get(t.employee_id, Z) + t.hours
    members = []
    for m in p.members:
        row = {
            **(_emp(people.get(m.employee_id)) or {}),
            "role": m.role,
            "bill_rate": m.bill_rate,
            "active": m.active,
            "hours": hours_by.get(m.employee_id, Z),
        }
        if pay:
            e = people.get(m.employee_id)
            row["cost_rate"] = ps.cost_rate(ctx, e, ctx.today) if e else None
        members.append(row)
    ub = ps.unbilled(ctx, p)
    d.update(
        notes=p.notes,
        item={"sku": item.sku, "name": item.name, "gst_rate": item.gst_rate} if item else None,
        closed_on=p.closed_on,
        members=members,
        milestones=[
            {
                "id": str(m.id),
                "line_no": m.line_no,
                "name": m.name,
                "due_date": m.due_date,
                "amount": m.amount,
                "status": m.status,
                "done_on": m.done_on,
                "late": m.status == "open" and m.due_date is not None and m.due_date < ctx.today,
                "invoice": {"id": str(live[m.invoice_id].id), "number": live[m.invoice_id].number}
                if m.invoice_id in live
                else None,
            }
            for m in p.milestones
        ],
        time=[_entry(t, people, live, pay=pay) for t in reversed(ts[-200:])],
        expenses=[
            {
                "id": str(x.id),
                "number": x.number,
                "date": x.date,
                "description": x.description,
                "amount": x.amount,
                "billable": x.billable,
                "employee": _emp(people.get(x.employee_id)) if x.employee_id else None,
                "reference": x.reference,
                "invoice": {"id": str(live[x.invoice_id].id), "number": live[x.invoice_id].number}
                if x.invoice_id in live
                else None,
            }
            for x in reversed(xs)
        ],
        ready_to_bill={
            "hours": sum((t.hours for t in ub.time), Z),
            "time": ub.time_value,
            "milestones": sum((m.amount for m in ub.milestones), Z),
            "expenses": sum((x.amount for x in ub.expenses), Z),
            "total": ub.amount,
        },
        written_off_hours=s["written_off_hours"],
        billable_hours=s["billable_hours"],
        expense_cost=s["expense_cost"],
        invoices=s["invoices"],
    )
    if pay:
        d.update(labour_cost=s["labour_cost"], no_cost_hours=s["no_cost_hours"])
    return d


def list_time(
    ctx: Ctx,
    *,
    status: str | None = None,
    project: str | None = None,
    employee: str | None = None,
    since: dt.date | None = None,
    pay: bool,
) -> list[dict[str, Any]]:
    q = select(TimeEntry, Project).join(Project, Project.id == TimeEntry.project_id)
    if status:
        q = q.where(TimeEntry.status == status)
    if project:
        q = q.where(func.upper(Project.code) == project.upper())
    if employee:
        q = q.join(Employee, Employee.id == TimeEntry.employee_id).where(func.upper(Employee.code) == employee.upper())
    if since:
        q = q.where(TimeEntry.date >= since)
    rows = list(ctx.session.execute(q.order_by(TimeEntry.date.desc(), TimeEntry.created_at.desc()).limit(500)))
    people = _names(ctx, {te.employee_id for te, _ in rows})
    live = ps.live_invoices(ctx, [te.invoice_id for te, _ in rows])
    out = []
    for te, p in rows:
        row = _entry(te, people, live, pay=pay)
        row["project"] = {"code": p.code, "name": p.name}
        out.append(row)
    return out


def overview(ctx: Ctx, *, pay: bool) -> dict[str, Any]:
    enabled = ctx.config.projects.enabled
    if not enabled:
        return {"enabled": False, "as_of": ctx.today}
    projects = list(ctx.session.execute(select(Project).where(Project.status.in_(ps.OPEN))).scalars())
    month = ctx.today.replace(day=1)
    hours_month = ctx.session.execute(
        select(func.coalesce(func.sum(TimeEntry.hours), 0)).where(
            TimeEntry.date >= month, TimeEntry.status != "rejected"
        )
    ).scalar_one()
    waiting = ctx.session.execute(
        select(func.count(), func.coalesce(func.sum(TimeEntry.hours), 0)).where(TimeEntry.status == "submitted")
    ).one()
    people = _names(ctx, {p.manager_id for p in projects})
    rows = [_row(ctx, p, people, pay=pay) for p in projects]
    late = list(
        ctx.session.execute(
            select(Milestone, Project)
            .join(Project, Project.id == Milestone.project_id)
            .where(Milestone.status == "open", Milestone.due_date < ctx.today, Project.status.in_(ps.OPEN))
            .order_by(Milestone.due_date)
        )
    )
    out: dict[str, Any] = {
        "enabled": True,
        "as_of": ctx.today,
        "active": sum(1 for p in projects if p.status == "active"),
        "on_hold": sum(1 for p in projects if p.status == "on_hold"),
        "hours_this_month": Decimal(hours_month),
        "waiting_entries": waiting[0],
        "waiting_hours": Decimal(waiting[1]),
        "unbilled": sum((r["unbilled"] for r in rows), Z),
        "over_budget": [
            {"code": r["code"], "name": r["name"], "used_pct": r["budget_hours_used_pct"]}
            for r in rows
            if r["budget_hours_used_pct"] is not None and r["budget_hours_used_pct"] >= 100
        ],
        "late_milestones": [
            {"project": p.code, "name": m.name, "due_date": m.due_date, "amount": m.amount} for m, p in late
        ],
        "projects": rows,
    }
    if pay:
        out["cost"] = sum((r["cost"] for r in rows), Z)
        out["margin"] = sum((r["margin"] for r in rows), Z)
    return out
