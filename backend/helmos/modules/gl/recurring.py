"""Recurring journals and automatic reversal of accruals.

A recurring journal is a template (lines, frequency, day of the month). ``gl.post_due_journals``
posts every occurrence that has fallen due, catching up missed ones in date order, and reverses
every accrual whose reversal date has come. It is safe to run any number of times: each
occurrence moves the template's next date on, and an entry is never reversed twice.
"""

from __future__ import annotations

import calendar
import uuid
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import aliased

from ...kernel.commands import command
from ...kernel.context import Ctx
from ...kernel.errors import InvalidInput, InvalidState, NotFound
from ..ledger import service as gl
from ..ledger.models import Account, JournalEntry
from . import schemas as S
from .commands import GST_KEYS, RECURRING, check_uncontrolled, mapped
from .models import RecurringJournal

ZERO = Decimal("0")
STEP = {"monthly": 1, "quarterly": 3, "yearly": 12}
MAX_CATCH_UP = 60  # occurrences per template per run, so a forgotten template can't flood the books


def _on_day(year: int, month: int, day: int) -> date:
    last = calendar.monthrange(year, month)[1]
    return date(year, month, min(day, last))


def _add_months(d: date, months: int, day: int) -> date:
    idx = d.year * 12 + d.month - 1 + months
    return _on_day(idx // 12, idx % 12 + 1, day)


def first_occurrence(start: date, day: int) -> date:
    first = _on_day(start.year, start.month, day)
    return first if first >= start else _add_months(first, 1, day)


def next_month_start(d: date) -> date:
    return date(d.year + (d.month == 12), d.month % 12 + 1, 1)


def _period_label(rj: RecurringJournal, on: date) -> str:
    if rj.frequency == "yearly":
        return f"{on:%Y}"
    if rj.frequency == "quarterly":
        return f"quarter to {_add_months(on, 2, 31):%b %Y}"
    return f"{on:%b %Y}"


def _get(ctx: Ctx, rid: uuid.UUID) -> RecurringJournal:
    rj = ctx.session.get(RecurringJournal, rid)
    if rj is None:
        raise NotFound("recurring journal not found")
    return rj


def _vars(ctx: Ctx, inp: S.CreateRecurringJournal) -> dict[str, Any]:
    return {
        "total": sum((ln.debit for ln in inp.lines), ZERO),
        "touches_gst": bool({ln.account for ln in inp.lines} & mapped(ctx, GST_KEYS)),
    }


@command(
    "gl.create_recurring_journal",
    stage="commit",
    doc_type="recurring_journal",
    rule_vars=_vars,
    amount=lambda ctx, inp: sum((ln.debit for ln in inp.lines), ZERO),
    title=lambda ctx, inp: f"Recurring journal: {inp.name} ({inp.frequency})",
)
def create_recurring_journal(ctx: Ctx, inp: S.CreateRecurringJournal) -> dict[str, Any]:
    """Set up a journal that posts on a schedule, such as monthly rent or an accrual for audit fees."""
    if ctx.session.execute(select(RecurringJournal.id).where(RecurringJournal.name == inp.name)).first():
        raise InvalidInput(f"a recurring journal called {inp.name!r} already exists")
    accounts = {ln.account for ln in inp.lines}
    check_uncontrolled(ctx, accounts)
    known = {
        c: (active, kind)
        for c, active, kind in ctx.session.execute(select(Account.code, Account.is_active, Account.type)).all()
    }
    bad = sorted(a for a in accounts if not known.get(a, (False, ""))[0])
    if bad:
        raise InvalidInput(f"unknown or inactive accounts: {bad}")
    gl.check_cost_centres(ctx, [(ln.account, known[ln.account][1], ln.cost_centre) for ln in inp.lines])
    first = first_occurrence(inp.start_date, inp.day)
    if inp.end_date is not None and first > inp.end_date:
        raise InvalidInput("no posting date falls between the start and end dates")
    total = sum((ln.debit for ln in inp.lines), ZERO)
    rj = RecurringJournal(
        tenant_id=ctx.tenant_id,
        name=inp.name,
        memo=inp.memo,
        lines=[
            {
                "account": ln.account,
                "debit": str(ln.debit),
                "credit": str(ln.credit),
                "note": ln.note,
                **({"cost_centre": ln.cost_centre} if ln.cost_centre else {}),
            }
            for ln in inp.lines
        ],
        total=total,
        frequency=inp.frequency,
        day=inp.day,
        start_date=inp.start_date,
        end_date=inp.end_date,
        next_date=first,
        auto_reverse=inp.auto_reverse,
        status="active",
        created_by=ctx.actor.key,
        created_at=ctx.now,
    )
    ctx.session.add(rj)
    ctx.session.flush()
    return {"id": str(rj.id), "name": rj.name, "next_date": rj.next_date, "total": str(total)}


@command(
    "gl.update_recurring_journal",
    stage="commit",
    doc_type="recurring_journal",
    title=lambda ctx, inp: f"{inp.action.capitalize()} a recurring journal",
)
def update_recurring_journal(ctx: Ctx, inp: S.UpdateRecurringJournal) -> dict[str, Any]:
    """Pause, resume or end a recurring journal. Entries already posted stay as they are."""
    rj = _get(ctx, inp.id)
    if rj.status == "ended":
        raise InvalidState(f"{rj.name} has ended; set up a new one instead")
    if inp.action == "pause":
        if rj.status == "paused":
            raise InvalidState(f"{rj.name} is already paused")
        rj.status = "paused"
    elif inp.action == "resume":
        if rj.status == "active":
            raise InvalidState(f"{rj.name} is already running")
        rj.status = "active"
        # Skip the dates missed while paused: resuming does not post the gap.
        while rj.next_date is not None and rj.next_date < ctx.today:
            rj.next_date = _add_months(rj.next_date, STEP[rj.frequency], rj.day)
        if rj.end_date is not None and rj.next_date is not None and rj.next_date > rj.end_date:
            rj.status, rj.next_date = "ended", None
    else:
        rj.status, rj.next_date = "ended", None
    ctx.session.flush()
    return {"id": str(rj.id), "status": rj.status, "next_date": rj.next_date}


def due_reversals(ctx: Ctx, through: date) -> list[JournalEntry]:
    rev = aliased(JournalEntry)
    return list(
        ctx.session.execute(
            select(JournalEntry)
            .outerjoin(rev, rev.reverses_id == JournalEntry.id)
            .where(JournalEntry.auto_reverse_on.is_not(None), JournalEntry.auto_reverse_on <= through, rev.id.is_(None))
            .order_by(JournalEntry.auto_reverse_on, JournalEntry.number)
        ).scalars()
    )


def due_templates(ctx: Ctx, through: date) -> list[RecurringJournal]:
    return list(
        ctx.session.execute(
            select(RecurringJournal)
            .where(RecurringJournal.status == "active", RecurringJournal.next_date <= through)
            .order_by(RecurringJournal.next_date, RecurringJournal.name)
        ).scalars()
    )


def _post_occurrence(ctx: Ctx, rj: RecurringJournal, on: date) -> JournalEntry:
    lines = [
        gl.Line(
            ln["account"],
            debit=Decimal(ln["debit"]),
            credit=Decimal(ln["credit"]),
            note=ln.get("note", ""),
            cost_centre=ln.get("cost_centre"),
        )
        for ln in rj.lines
    ]
    return gl.post(
        ctx,
        on=on,
        memo=f"{rj.memo} ({_period_label(rj, on)})",
        lines=lines,
        source_type=RECURRING,
        source_id=str(rj.id),
        auto_reverse_on=next_month_start(on) if rj.auto_reverse else None,
    )


@command(
    "gl.post_due_journals", stage="commit", doc_type="journal", title=lambda ctx, inp: "Post due recurring journals"
)
def post_due_journals(ctx: Ctx, inp: S.PostDueJournals) -> dict[str, Any]:
    """Post every recurring journal that has fallen due and reverse every accrual whose date has come."""
    through = inp.through or ctx.today
    if through > ctx.today:
        raise InvalidInput("entries can be posted up to today at the latest")
    lock = gl.locked_through(ctx)
    posted: list[dict[str, Any]] = []
    held: list[str] = []
    for rj in due_templates(ctx, through):
        check_uncontrolled(ctx, {ln["account"] for ln in rj.lines})
        n = 0
        while rj.next_date is not None and rj.next_date <= through and n < MAX_CATCH_UP:
            on = rj.next_date
            if lock is not None and on <= lock:
                held.append(f"{rj.name} on {on.isoformat()}: the books are closed up to {lock.isoformat()}")
                break
            je = _post_occurrence(ctx, rj, on)
            posted.append({"name": rj.name, "number": je.number, "date": on, "total": str(rj.total)})
            rj.posted_count += 1
            rj.last_posted_on = on
            nxt = _add_months(on, STEP[rj.frequency], rj.day)
            if rj.end_date is not None and nxt > rj.end_date:
                rj.status, rj.next_date = "ended", None
            else:
                rj.next_date = nxt
            n += 1
    reversed_: list[dict[str, Any]] = []
    for je in due_reversals(ctx, through):
        on = je.auto_reverse_on
        assert on is not None
        if lock is not None and on <= lock:
            held.append(f"reversal of {je.number} on {on.isoformat()}: the books are closed")
            continue
        rev = gl.reverse(ctx, je.id, on=on, memo=f"Automatic reversal of accrual {je.number}")
        reversed_.append({"number": rev.number, "reverses": je.number, "date": on})
    ctx.session.flush()
    return {"posted": posted, "reversed": reversed_, "held": held}
