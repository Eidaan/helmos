"""Project commands.

A project is active, on hold, completed or cancelled. Time is logged (submitted) and then
approved or rejected by someone other than the person who logged it; approval fixes its
cost rate from the person's salary on that day. Ledger postings:

* Project expense: Dr project expenses, Cr bank (or cash).
* Billing goes through an ordinary GST invoice (``o2c.create_invoice``), which posts
  receivable, revenue and output GST when it is submitted.

Labour cost is not posted again: salaries are already in the books through payroll. A
project's cost is a management figure, shown only to people who can see pay.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections import defaultdict
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select

from ...kernel.base import utcnow
from ...kernel.commands import command
from ...kernel.context import Ctx
from ...kernel.errors import Forbidden, InvalidInput, InvalidState, NotFound
from ...kernel.numbering import next_number
from ..hr import service as hs
from ..hr.models import Employee
from ..ledger import service as gl
from ..o2c import commands as o2c
from ..o2c import schemas as OS
from ..o2c.models import Customer, Item
from . import schemas as S
from . import service as ps
from .models import Milestone, Project, ProjectExpense, ProjectMember, TimeEntry

Z = Decimal("0")


def _customer(ctx: Ctx, code: str) -> Customer:
    c = ctx.session.execute(select(Customer).where(func.upper(Customer.code) == code.upper())).scalar_one_or_none()
    if c is None:
        raise NotFound(f"customer {code} not found")
    return c


def _item(ctx: Ctx, sku: str | None) -> Item | None:
    sku = sku or ctx.config.projects.billing_sku
    if not sku:
        return None
    it = ctx.session.execute(select(Item).where(func.lower(Item.sku) == sku.lower())).scalar_one_or_none()
    if it is None or not it.is_active:
        raise NotFound(f"item {sku} not found or inactive")
    if it.is_stock_item and ctx.config.inventory.enabled:
        raise InvalidInput(f"{it.sku} is a stock item; projects bill through a service item")
    return it


def _employee(ctx: Ctx, code: str) -> Employee:
    e = hs.employee(ctx, code)
    if e.status != "active":
        raise InvalidState(f"{e.code} {e.name} has left")
    return e


def _member(ctx: Ctx, p: Project, e: Employee, inp: S.MemberIn, on: dt.date) -> ProjectMember:
    m = ps.member(ctx, p, e.id)
    if m is None:
        m = ProjectMember(tenant_id=ctx.tenant_id, project_id=p.id, employee_id=e.id, added_on=on)
        p.members.append(m)
    m.bill_rate, m.role, m.active = inp.bill_rate, inp.role, True
    return m


def _open(p: Project) -> None:
    if p.status not in ps.OPEN:
        raise InvalidState(f"project {p.code} is {p.status}")


def _out(p: Project) -> dict[str, Any]:
    return {"id": str(p.id), "code": p.code, "name": p.name, "status": p.status, "billing": p.billing}


def _entries(ctx: Ctx, ids: list[uuid.UUID]) -> list[TimeEntry]:
    rows = list(ctx.session.execute(select(TimeEntry).where(TimeEntry.id.in_(ids)).with_for_update()).scalars())
    if len(rows) != len(set(ids)):
        raise NotFound("some time entries were not found")
    return rows


# ------------------------------------------------------------------ projects


@command("proj.create_project", stage="commit", doc_type="project")
def create_project(ctx: Ctx, inp: S.CreateProject) -> dict[str, Any]:
    """Open a project with its team, rates, budget and milestones."""
    ps.require_enabled(ctx)
    code = inp.code or next_number(ctx, "project", inp.start_date)
    if code.lower() in ("time", "new"):
        raise InvalidInput(f"{code} is reserved; pick another project code")
    if ctx.session.execute(select(Project.id).where(func.upper(Project.code) == code.upper())).first():
        raise InvalidState(f"project {code} already exists")
    cust = _customer(ctx, inp.customer) if inp.customer else None
    item = _item(ctx, inp.item) if inp.billing != "internal" else None
    if inp.billing != "internal" and item is None:
        raise InvalidInput("name the service item to bill with, or set projects.billing_sku")
    total_ms = sum((m.amount for m in inp.milestones), Z)
    if inp.billing == "fixed" and total_ms > inp.contract_value:
        raise InvalidInput(f"milestones add up to {total_ms}, more than the contract value {inp.contract_value}")
    if inp.billing == "time_material" and total_ms:
        raise InvalidInput("milestones on a time and materials project carry no amount")
    p = Project(
        tenant_id=ctx.tenant_id,
        code=code,
        name=inp.name,
        customer_id=cust.id if cust else None,
        billing=inp.billing,
        start_date=inp.start_date,
        end_date=inp.end_date,
        manager_id=_employee(ctx, inp.manager).id if inp.manager else None,
        item_id=item.id if item else None,
        contract_value=inp.contract_value,
        budget_hours=inp.budget_hours,
        budget_cost=inp.budget_cost,
        notes=inp.notes,
        created_by=ctx.actor.key,
    )
    ctx.session.add(p)
    seen: set[str] = set()
    for mi in inp.members:
        if mi.employee.upper() in seen:
            raise InvalidInput(f"{mi.employee} is listed twice")
        seen.add(mi.employee.upper())
        _member(ctx, p, _employee(ctx, mi.employee), mi, inp.start_date)
    for i, ms in enumerate(inp.milestones, start=1):
        p.milestones.append(
            Milestone(tenant_id=ctx.tenant_id, line_no=i, name=ms.name, due_date=ms.due_date, amount=ms.amount)
        )
    ctx.session.flush()
    out = _out(p)
    out["members"] = len(p.members)
    out["milestones"] = len(p.milestones)
    if inp.billing == "fixed" and total_ms < inp.contract_value:
        out["note"] = f"milestones cover {total_ms} of the {inp.contract_value} contract; add the rest later"
    return out


@command("proj.update_project", stage="commit", doc_type="project")
def update_project(ctx: Ctx, inp: S.UpdateProject) -> dict[str, Any]:
    """Change a project's name, end date, manager, billing item or notes."""
    ps.require_enabled(ctx)
    p = ps.project_ref(ctx, inp.project_id, inp.code, lock=True)
    changed = []
    if inp.name is not None:
        p.name = inp.name
        changed.append("name")
    if inp.end_date is not None:
        if inp.end_date < p.start_date:
            raise InvalidInput("the end date is before the start date")
        p.end_date = inp.end_date
        changed.append("end_date")
    if inp.manager is not None:
        p.manager_id = _employee(ctx, inp.manager).id
        changed.append("manager")
    if inp.item is not None:
        if p.billing == "internal":
            raise InvalidInput("an internal project bills nothing")
        it = _item(ctx, inp.item)
        assert it is not None
        p.item_id = it.id
        changed.append("item")
    if inp.notes is not None:
        p.notes = inp.notes
        changed.append("notes")
    if not changed:
        raise InvalidInput("nothing to change")
    return {**_out(p), "changed": changed}


@command("proj.set_status", stage="commit", doc_type="project")
def set_status(ctx: Ctx, inp: S.SetStatus) -> dict[str, Any]:
    """Put a project on hold, resume it, complete it (nothing left to approve or bill) or
    cancel it (nothing billed yet)."""
    ps.require_enabled(ctx)
    p = ps.project_ref(ctx, inp.project_id, inp.code, lock=True)
    if p.status == inp.status:
        raise InvalidState(f"project {p.code} is already {p.status}")
    if p.status in ("completed", "cancelled") and inp.status != "active":
        raise InvalidState(f"project {p.code} is {p.status}")
    if inp.status == "completed":
        t = ps.totals(ctx, p)
        if t.hours_waiting:
            raise InvalidState(f"{ps.fmt_hours(t.hours_waiting)} hours on {p.code} still wait for approval")
        if t.unbilled:
            raise InvalidState(f"{t.unbilled} on {p.code} is not billed yet; bill it or write the time off first")
        open_ms = [m.name for m in p.milestones if m.status == "open"]
        if open_ms and p.billing == "fixed":
            raise InvalidState(f"milestones still open on {p.code}: {', '.join(open_ms)}")
        p.closed_on = ctx.today
    elif inp.status == "cancelled":
        t = ps.totals(ctx, p)
        if t.billed:
            raise InvalidState(f"{p.code} has {t.billed} billed; complete it instead")
        p.closed_on = ctx.today
    else:
        p.closed_on = None
    before = p.status
    p.status = inp.status
    return {**_out(p), "was": before}


def _budget_vars(ctx: Ctx, inp: S.SetBudget) -> dict[str, Any]:
    try:
        p = ps.project_ref(ctx, inp.project_id, inp.code)
    except NotFound:
        return {"change_pct": 0}
    changes = [Decimal("0")]
    for new, old in (
        (inp.budget_hours, p.budget_hours),
        (inp.budget_cost, p.budget_cost),
        (inp.contract_value, p.contract_value),
    ):
        if new is not None and old > 0:
            changes.append((new - old) * 100 / old)
    return {"change_pct": float(max(changes))}


@command("proj.set_budget", stage="commit", doc_type="project", rule_vars=_budget_vars)
def set_budget(ctx: Ctx, inp: S.SetBudget) -> dict[str, Any]:
    """Change a project's budget hours, budget cost or contract value."""
    ps.require_enabled(ctx)
    p = ps.project_ref(ctx, inp.project_id, inp.code, lock=True)
    _open(p)
    if inp.budget_hours is None and inp.budget_cost is None and inp.contract_value is None:
        raise InvalidInput("nothing to change")
    if inp.contract_value is not None:
        if p.billing != "fixed":
            raise InvalidInput("only a fixed-price project has a contract value")
        ms = sum((m.amount for m in p.milestones), Z)
        if inp.contract_value < ms:
            raise InvalidInput(f"milestones already add up to {ms}")
        p.contract_value = inp.contract_value
    if inp.budget_hours is not None:
        p.budget_hours = inp.budget_hours
    if inp.budget_cost is not None:
        p.budget_cost = inp.budget_cost
    v = _budget_vars(ctx, inp)
    return {
        **_out(p),
        "budget_hours": p.budget_hours,
        "budget_cost": p.budget_cost,
        "contract_value": p.contract_value,
        "change_pct": v["change_pct"],
    }


@command("proj.add_member", stage="commit", doc_type="project")
def add_member(ctx: Ctx, inp: S.AddMember) -> dict[str, Any]:
    """Add someone to the team, or change their rate or role."""
    ps.require_enabled(ctx)
    p = ps.project_ref(ctx, inp.project_id, inp.code, lock=True)
    _open(p)
    e = _employee(ctx, inp.employee)
    m = _member(ctx, p, e, inp, ctx.today)
    ctx.session.flush()
    return {**_out(p), "employee": e.code, "bill_rate": m.bill_rate, "role": m.role}


@command("proj.remove_member", stage="commit", doc_type="project")
def remove_member(ctx: Ctx, inp: S.RemoveMember) -> dict[str, Any]:
    """Take someone off the team. Their logged time stays."""
    ps.require_enabled(ctx)
    p = ps.project_ref(ctx, inp.project_id, inp.code, lock=True)
    e = hs.employee(ctx, inp.employee)
    m = ps.member(ctx, p, e.id)
    if m is None or not m.active:
        raise InvalidState(f"{e.code} is not on {p.code}")
    m.active = False
    return {**_out(p), "employee": e.code}


# ------------------------------------------------------------------ milestones


@command("proj.add_milestone", stage="commit", doc_type="project")
def add_milestone(ctx: Ctx, inp: S.AddMilestone) -> dict[str, Any]:
    """Add a milestone; on a fixed-price project its amount is billed when it is done."""
    ps.require_enabled(ctx)
    p = ps.project_ref(ctx, inp.project_id, inp.code, lock=True)
    _open(p)
    if p.billing != "fixed" and inp.amount:
        raise InvalidInput("only milestones on a fixed-price project carry an amount")
    total = sum((m.amount for m in p.milestones), Z) + inp.amount
    if p.billing == "fixed" and total > p.contract_value:
        raise InvalidInput(f"milestones would add up to {total}, more than the contract value {p.contract_value}")
    m = Milestone(
        tenant_id=ctx.tenant_id,
        line_no=len(p.milestones) + 1,
        name=inp.name,
        due_date=inp.due_date,
        amount=inp.amount,
    )
    p.milestones.append(m)
    ctx.session.flush()
    return {**_out(p), "milestone_id": str(m.id), "name": m.name, "amount": m.amount}


@command("proj.complete_milestone", stage="commit", doc_type="project")
def complete_milestone(ctx: Ctx, inp: S.CompleteMilestone) -> dict[str, Any]:
    """Mark a milestone done, which makes its amount ready to bill."""
    ps.require_enabled(ctx)
    m = ctx.session.execute(
        select(Milestone).where(Milestone.id == inp.milestone_id).with_for_update()
    ).scalar_one_or_none()
    if m is None:
        raise NotFound("milestone not found")
    p = ps.project(ctx, m.project_id)
    _open(p)
    if m.status == "done":
        raise InvalidState(f"{m.name} is already done")
    on = inp.done_on or ctx.today
    if on > ctx.today:
        raise InvalidInput("a milestone cannot be done in the future")
    m.status, m.done_on = "done", on
    return {**_out(p), "milestone_id": str(m.id), "name": m.name, "amount": m.amount, "ready_to_bill": m.amount > 0}


# ------------------------------------------------------------------ time


@command("proj.log_time", stage="draft", doc_type="time_entry")
def log_time(ctx: Ctx, inp: S.LogTime) -> dict[str, Any]:
    """Log hours on a project for a day. The entry waits for approval."""
    ps.require_enabled(ctx)
    cfg = ctx.config.projects
    p = ps.project_ref(ctx, inp.project_id, inp.code)
    if p.status != "active":
        raise InvalidState(f"project {p.code} is {p.status}; time cannot be logged on it")
    me = ps.actor_employee(ctx)
    if inp.employee:
        e = hs.employee(ctx, inp.employee)
        if (me is None or me.id != e.id) and not ctx.actor.can("proj.decide_time"):
            raise Forbidden("logging time for someone else needs the right to approve time")
    elif me is not None:
        e = me
    else:
        raise InvalidInput("say whose time this is: no employee record matches your email")
    m = ps.member(ctx, p, e.id)
    if m is None or not m.active:
        raise InvalidState(f"{e.code} {e.name} is not on the {p.code} team")
    if inp.date > ctx.today:
        raise InvalidInput("time cannot be logged for a future day")
    if inp.date < p.start_date:
        raise InvalidInput(f"{p.code} starts on {p.start_date.isoformat()}")
    if (ctx.today - inp.date).days > cfg.lock_after_days:
        raise InvalidInput(f"time older than {cfg.lock_after_days} days cannot be logged")
    if inp.date < e.join_date or (e.exit_date and inp.date > e.exit_date):
        raise InvalidInput(f"{e.code} was not employed on {inp.date.isoformat()}")
    day = ps.day_hours(ctx, e.id, inp.date)
    if day + inp.hours > cfg.max_hours_per_day:
        raise InvalidInput(
            f"{e.code} would have {ps.fmt_hours(day + inp.hours)} hours on {inp.date.isoformat()}, "
            f"more than {ps.fmt_hours(cfg.max_hours_per_day)}"
        )
    billable = p.billing == "time_material" if inp.billable is None else inp.billable
    if billable and p.billing == "internal":
        raise InvalidInput("time on an internal project is not billable")
    te = TimeEntry(
        tenant_id=ctx.tenant_id,
        project_id=p.id,
        employee_id=e.id,
        date=inp.date,
        hours=inp.hours,
        task=inp.task,
        billable=billable,
        bill_rate=m.bill_rate if billable else Z,
        created_by=ctx.actor.key,
    )
    ctx.session.add(te)
    ctx.session.flush()
    return {
        "id": str(te.id),
        "project": p.code,
        "employee": e.code,
        "date": te.date,
        "hours": te.hours,
        "billable": te.billable,
        "status": te.status,
    }


def _decide_title(ctx: Ctx, inp: S.DecideTime) -> str:
    verb = "Approve" if inp.approve else "Reject"
    return f"{verb} {len(inp.entry_ids)} time {'entry' if len(inp.entry_ids) == 1 else 'entries'}"


@command("proj.decide_time", stage="commit", doc_type="time_entry", title=_decide_title)
def decide_time(ctx: Ctx, inp: S.DecideTime) -> dict[str, Any]:
    """Approve or reject logged time. Nobody approves their own time."""
    ps.require_enabled(ctx)
    rows = _entries(ctx, inp.entry_ids)
    me = ps.actor_employee(ctx)
    if not inp.approve and not inp.note:
        raise InvalidInput("say why the time is rejected")
    missing_cost: set[str] = set()
    hours = Z
    for te in rows:
        if te.status != "submitted":
            raise InvalidState(f"an entry for {te.date.isoformat()} is already {te.status}")
        if me is not None and te.employee_id == me.id:
            raise Forbidden("someone else approves your time")
        e = hs.employee(ctx, te.employee_id)
        if inp.approve:
            rate = ps.cost_rate(ctx, e, te.date)
            if rate is None:
                missing_cost.add(e.code)
            te.cost_rate = rate
        te.status = "approved" if inp.approve else "rejected"
        te.decided_by, te.decided_at, te.decision_note = ctx.actor.key, utcnow(), inp.note
        hours += te.hours
    out: dict[str, Any] = {"entries": len(rows), "hours": hours, "status": "approved" if inp.approve else "rejected"}
    if missing_cost:
        out["note"] = f"no salary on file for {', '.join(sorted(missing_cost))}; their hours carry no cost"
    return out


def _write_off_vars(ctx: Ctx, inp: S.WriteOffTime) -> dict[str, Any]:
    rows = ctx.session.execute(select(TimeEntry).where(TimeEntry.id.in_(inp.entry_ids))).scalars()
    return {"value": float(sum((r.value for r in rows), Z))}


def _write_off_amount(ctx: Ctx, inp: S.WriteOffTime) -> Decimal:
    return Decimal(str(_write_off_vars(ctx, inp)["value"]))


@command(
    "proj.write_off_time",
    stage="commit",
    effect="destructive",
    doc_type="time_entry",
    rule_vars=_write_off_vars,
    amount=_write_off_amount,
)
def write_off_time(ctx: Ctx, inp: S.WriteOffTime) -> dict[str, Any]:
    """Stop approved billable time from being billed (it still counts as cost)."""
    ps.require_enabled(ctx)
    rows = _entries(ctx, inp.entry_ids)
    live = ps.live_invoices(ctx, [r.invoice_id for r in rows])
    value = Z
    for te in rows:
        if te.status != "approved" or not te.billable or te.written_off:
            raise InvalidState(f"the entry for {te.date.isoformat()} is not approved billable time")
        if te.invoice_id in live:
            raise InvalidState(f"the entry for {te.date.isoformat()} is on invoice {live[te.invoice_id].number}")
        te.written_off = True
        te.decision_note = inp.reason
        value += te.value
    return {"entries": len(rows), "value": value}


# ------------------------------------------------------------------ expenses


@command("proj.record_expense", stage="commit", doc_type="project_expense")
def record_expense(ctx: Ctx, inp: S.RecordExpense) -> dict[str, Any]:
    """Record money paid for a project and post it (Dr project expenses, Cr bank or cash)."""
    ps.require_enabled(ctx)
    p = ps.project_ref(ctx, inp.project_id, inp.code)
    _open(p)
    on = inp.date or ctx.today
    if on > ctx.today:
        raise InvalidInput("an expense cannot be dated in the future")
    if inp.billable and p.billing == "internal":
        raise InvalidInput("an internal project bills nothing")
    e = hs.employee(ctx, inp.employee) if inp.employee else None
    number = next_number(ctx, "project_expense", on)
    m = ctx.config.coa.mapping
    je = gl.post(
        ctx,
        on=on,
        memo=f"{p.code} expense: {inp.description}",
        lines=[gl.Line(m["project_expenses"], debit=inp.amount), gl.Line(m[inp.paid_from], credit=inp.amount)],
        source_type="project_expense",
        source_id=number,
    )
    x = ProjectExpense(
        tenant_id=ctx.tenant_id,
        number=number,
        project_id=p.id,
        date=on,
        description=inp.description,
        amount=inp.amount,
        billable=inp.billable,
        employee_id=e.id if e else None,
        reference=inp.reference,
        journal_entry_id=je.id,
        created_by=ctx.actor.key,
    )
    ctx.session.add(x)
    ctx.session.flush()
    return {"id": str(x.id), "number": number, "project": p.code, "amount": x.amount, "journal_entry": je.number}


# ------------------------------------------------------------------ billing


def _invoice_title(ctx: Ctx, inp: S.CreateProjectInvoice) -> str:
    try:
        p = ps.project_ref(ctx, inp.project_id, inp.code)
    except NotFound:
        return "Draft a project invoice"
    return f"Draft an invoice for {p.code} {p.name}"


def _invoice_amount(ctx: Ctx, inp: S.CreateProjectInvoice) -> Decimal | None:
    try:
        p = ps.project_ref(ctx, inp.project_id, inp.code)
    except NotFound:
        return None
    return ps.unbilled(ctx, p, upto=inp.upto).amount


@command(
    "proj.create_invoice",
    stage="draft",
    doc_type="invoice",
    title=_invoice_title,
    amount=_invoice_amount,
)
def create_invoice(ctx: Ctx, inp: S.CreateProjectInvoice) -> dict[str, Any]:
    """Draft a GST invoice for a project's approved hours, finished milestones and billable
    expenses. It is a draft: nothing is posted or sent until someone submits it."""
    ps.require_enabled(ctx)
    p = ps.project_ref(ctx, inp.project_id, inp.code, lock=True)
    if p.billing == "internal":
        raise InvalidState(f"{p.code} is internal and bills nothing")
    if p.customer_id is None or p.item_id is None:
        raise InvalidState(f"{p.code} needs a customer and a billing item")
    if p.status == "cancelled":
        raise InvalidState(f"project {p.code} is cancelled")
    ub = ps.unbilled(ctx, p, upto=inp.upto)
    time = ub.time if inp.time else []
    milestones = ub.milestones if inp.milestones else []
    expenses = ub.expenses if inp.expenses else []
    if not (time or milestones or expenses):
        raise InvalidState(f"nothing on {p.code} is ready to bill")
    lines: list[OS.LineIn] = []
    groups: dict[tuple[uuid.UUID, Decimal], list[TimeEntry]] = defaultdict(list)
    for te in time:
        groups[(te.employee_id, te.bill_rate)].append(te)
    for (emp_id, rate), rows in sorted(groups.items(), key=lambda g: hs.employee(ctx, g[0][0]).code):
        e = hs.employee(ctx, emp_id)
        hours = sum((r.hours for r in rows), Z)
        first, last = min(r.date for r in rows), max(r.date for r in rows)
        span = first.strftime("%d %b") if first == last else f"{first.strftime('%d %b')} to {last.strftime('%d %b %Y')}"
        lines.append(
            OS.LineIn(
                item_id=p.item_id,
                qty=hours,
                rate=rate,
                description=f"{p.name}: {e.name}, {ps.fmt_hours(hours)} hours, {span}",
            )
        )
    for ms in milestones:
        lines.append(OS.LineIn(item_id=p.item_id, qty=Decimal("1"), rate=ms.amount, description=f"{p.name}: {ms.name}"))
    for x in expenses:
        lines.append(
            OS.LineIn(
                item_id=p.item_id, qty=Decimal("1"), rate=x.amount, description=f"{p.name}: {x.description} (at cost)"
            )
        )
    inv = o2c.create_invoice(
        ctx,
        OS.CreateInvoice(
            customer_id=p.customer_id,
            lines=lines,
            date=inp.date,
            notes=f"Project {p.code} {p.name}",
        ),
    )
    inv_id = uuid.UUID(inv["id"])
    for row in [*time, *milestones, *expenses]:
        row.invoice_id = inv_id
    return {
        **inv,
        "project": p.code,
        "hours": sum((te.hours for te in time), Z),
        "milestones": len(milestones),
        "expenses": len(expenses),
        "before_gst": sum((te.value for te in time), Z)
        + sum((m.amount for m in milestones), Z)
        + sum((x.amount for x in expenses), Z),
    }
