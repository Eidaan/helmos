"""Work centres, routings and operation confirmations.

A routing is a BOM's list of operations, each at a work centre with a setup time (once per
work order) and a run time (per unit). A work order copies the routing when it is raised.
Confirming an operation reports good and scrapped quantity and the hours spent; the hours,
at the work centre's labour and overhead rates, are charged to the order:

* Confirmation: Dr work in progress; Cr conversion costs absorbed (on the work centre's
  cost centre, so the centre's spend shows what its hours recovered)
* Cancelled confirmation: the same entry reversed

Good quantity flows from one operation to the next, and finished goods can be received only
up to what the last operation passed as good.
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import select

from ...kernel.commands import command
from ...kernel.context import Ctx
from ...kernel.errors import InvalidInput, InvalidState, NotFound
from ..inv import service as st
from ..ledger import service as gl
from ..ledger.models import CostCentre
from . import schemas as S
from . import service as mf
from .models import Bom, BomOperation, OperationConfirmation, WorkCentre, WorkOrder, WorkOrderOperation

Z = Decimal("0")


def _centre(ctx: Ctx, code: str | None) -> str | None:
    if not code:
        return None
    if not ctx.config.controlling.enabled:
        raise InvalidInput("this company does not use cost centres")
    cc = ctx.session.execute(select(CostCentre).where(CostCentre.code == code)).scalar_one_or_none()
    if cc is None:
        raise InvalidInput(f"unknown cost centre {code}")
    if not cc.is_active:
        raise InvalidInput(f"cost centre {code} is switched off")
    return cc.code


def _wc_out(wc: WorkCentre) -> dict[str, Any]:
    return {"code": wc.code, "name": wc.name, "rate": wc.rate, "is_active": wc.is_active}


@command("mfg.create_work_centre", stage="commit", doc_type="work_centre")
def create_work_centre(ctx: Ctx, inp: S.CreateWorkCentre) -> dict[str, Any]:
    """Add a machine, line or desk where operations run, with its capacity and hourly rates."""
    mf.require_enabled(ctx)
    mf.ensure_work_centres(ctx)
    if ctx.session.execute(select(WorkCentre.id).where(WorkCentre.code == inp.code)).first():
        raise InvalidState(f"work centre {inp.code} already exists")
    wc = WorkCentre(
        tenant_id=ctx.tenant_id,
        code=inp.code,
        name=inp.name,
        cost_centre=_centre(ctx, inp.cost_centre),
        hours_per_day=inp.hours_per_day,
        days_per_week=inp.days_per_week,
        labour_rate=inp.labour_rate,
        overhead_rate=inp.overhead_rate,
        notes=inp.notes,
        created_at=ctx.now,
    )
    ctx.session.add(wc)
    ctx.session.flush()
    return _wc_out(wc)


@command("mfg.update_work_centre", stage="commit", doc_type="work_centre")
def update_work_centre(ctx: Ctx, inp: S.UpdateWorkCentre) -> dict[str, Any]:
    """Change a work centre's name, cost centre, capacity or rates, or switch it off."""
    mf.require_enabled(ctx)
    wc = mf.work_centre(ctx, inp.code)
    if inp.name is not None:
        wc.name = inp.name
    if inp.clear_cost_centre:
        wc.cost_centre = None
    elif inp.cost_centre is not None:
        wc.cost_centre = _centre(ctx, inp.cost_centre)
    for f in ("hours_per_day", "days_per_week", "labour_rate", "overhead_rate", "notes"):
        v = getattr(inp, f)
        if v is not None:
            setattr(wc, f, v)
    if inp.is_active is False and wc.is_active:
        used = ctx.session.execute(
            select(Bom.code)
            .join(BomOperation, BomOperation.bom_id == Bom.id)
            .where(BomOperation.work_centre_id == wc.id, Bom.is_active.is_(True))
            .limit(1)
        ).scalar_one_or_none()
        if used:
            raise InvalidState(f"BOM {used} routes through {wc.code}; change its routing first")
        wc.is_active = False
    elif inp.is_active:
        wc.is_active = True
    ctx.session.flush()
    return _wc_out(wc)


def build_operations(ctx: Ctx, b: Bom, ops: list[S.OperationIn]) -> None:
    """Replace a BOM's routing with ``ops`` (numbered 10, 20, 30 when no sequence is given)."""
    mf.ensure_work_centres(ctx)
    b.operations.clear()
    ctx.session.flush()
    seen: set[int] = set()
    for i, o in enumerate(ops, start=1):
        seq = o.seq or i * 10
        if seq in seen:
            raise InvalidInput(f"operation {seq} appears twice; number each step once")
        seen.add(seq)
        wc = mf.work_centre(ctx, o.work_centre)
        if not wc.is_active:
            raise InvalidState(f"work centre {wc.code} is switched off")
        if o.setup_minutes == 0 and o.run_minutes == 0:
            raise InvalidInput(f"operation {seq} takes no time; give its setup or run minutes")
        b.operations.append(
            BomOperation(
                tenant_id=ctx.tenant_id,
                seq=seq,
                work_centre_id=wc.id,
                description=o.description,
                setup_minutes=o.setup_minutes,
                run_minutes=o.run_minutes,
            )
        )
    b.operations.sort(key=lambda op: op.seq)


@command("mfg.set_bom_routing", stage="commit", doc_type="bom")
def set_bom_routing(ctx: Ctx, inp: S.SetBomRouting) -> dict[str, Any]:
    """Replace a BOM's routing, or remove it and go back to a flat conversion cost."""
    mf.require_enabled(ctx)
    b = mf.bom(ctx, inp.code)
    build_operations(ctx, b, inp.operations)
    if inp.operations:
        b.conversion_cost = Z
    elif inp.conversion_cost is not None:
        b.conversion_cost = inp.conversion_cost
    ctx.session.flush()
    roll = mf.roll_up(ctx, b)
    return {
        "code": b.code,
        "operations": len(b.operations),
        "conversion_per_unit": roll.conversion,
        "unit_cost": roll.unit_cost,
    }


def copy_routing(ctx: Ctx, wo: WorkOrder, b: Bom) -> Decimal:
    """Give a new work order the BOM's operations with standard hours for its quantity.

    Returns the planned conversion cost.
    """
    total = Z
    for op in b.operations:
        wc = ctx.session.get(WorkCentre, op.work_centre_id)
        assert wc is not None
        setup, run = mf.op_hours(op, wo.qty)
        wo.operations.append(
            WorkOrderOperation(
                tenant_id=ctx.tenant_id,
                seq=op.seq,
                work_centre_id=wc.id,
                description=op.description,
                setup_hours=setup,
                run_hours=run,
                labour_rate=wc.labour_rate,
                overhead_rate=wc.overhead_rate,
            )
        )
        total += (setup + run) * wc.rate
    wo.routed = bool(b.operations)
    return st.money(total)


def refresh_rates(ctx: Ctx, wo: WorkOrder) -> None:
    """On release, the operations take the work centres' current rates."""
    for op in wo.operations:
        wc = ctx.session.get(WorkCentre, op.work_centre_id)
        assert wc is not None
        op.labour_rate, op.overhead_rate = wc.labour_rate, wc.overhead_rate
    if wo.routed:
        wo.planned_conversion = st.money(sum((op.planned_hours * op.rate for op in wo.operations), Z))


def _wo(ctx: Ctx, wo_id: uuid.UUID) -> WorkOrder:
    wo = ctx.session.execute(select(WorkOrder).where(WorkOrder.id == wo_id).with_for_update()).scalar_one_or_none()
    if wo is None:
        raise NotFound("work order not found")
    return wo


def _previous_good(wo: WorkOrder, op: WorkOrderOperation) -> Decimal:
    """What the operation before this one has passed on; the order quantity for the first."""
    before = [o for o in wo.operations if o.seq < op.seq]
    return before[-1].qty_good if before else wo.qty


def _title(ctx: Ctx, inp: S.ConfirmOperation) -> str:
    wo = ctx.session.get(WorkOrder, inp.work_order_id)
    num = wo.number if wo else "a work order"
    return f"Confirm operation {inp.seq} on {num}: {st.fmt_qty(inp.qty_good)} good"


@command("mfg.confirm_operation", stage="commit", doc_type="work_order", title=_title)
def confirm_operation(ctx: Ctx, inp: S.ConfirmOperation) -> dict[str, Any]:
    """Report good and scrapped quantity and hours on an operation; the hours go to work in progress."""
    from .commands import _acct, _date, _log, _post

    mf.require_enabled(ctx)
    wo = _wo(ctx, inp.work_order_id)
    if not wo.routed:
        raise InvalidState(f"{wo.number} has no routing; it is costed from its BOM's conversion cost")
    if wo.status not in ("released", "in_progress"):
        raise InvalidState(f"{wo.number} is {wo.status}; only a released order can be confirmed")
    op = next((o for o in wo.operations if o.seq == inp.seq), None)
    if op is None:
        raise NotFound(f"{wo.number} has no operation {inp.seq}")
    if op.status == "done":
        raise InvalidState(f"operation {op.seq} on {wo.number} is finished; cancel its last confirmation to reopen it")
    on = _date(ctx, wo, inp.date)
    moved = inp.qty_good + inp.qty_scrap
    available = _previous_good(wo, op) - op.qty_good - op.qty_scrap
    if moved > available:
        raise InvalidState(
            f"operation {op.seq} can take {st.fmt_qty(max(available, Z))} more; "
            "the step before it has not passed on any more good units"
        )
    first = op.actual_setup_hours == 0 and op.actual_run_hours == 0 and op.qty_good == 0 and op.qty_scrap == 0
    setup = inp.setup_hours if inp.setup_hours is not None else (op.setup_hours if first else Z)
    if inp.run_hours is not None:
        run = inp.run_hours
    else:
        run = (op.run_hours * moved / wo.qty).quantize(mf.MILLI) if wo.qty else Z
    if moved == 0 and setup == 0 and run == 0 and not inp.final:
        raise InvalidInput("nothing to confirm: give a quantity, hours, or mark the operation finished")
    labour = st.money((setup + run) * op.labour_rate)
    overhead = st.money((setup + run) * op.overhead_rate)
    cost = labour + overhead
    wc = ctx.session.get(WorkCentre, op.work_centre_id)
    assert wc is not None
    jid = _post(
        ctx,
        wo,
        on,
        f"{wc.code} hours on {wo.number}, operation {op.seq}",
        [
            gl.Line(_acct(ctx, "wip"), debit=cost),
            gl.Line(_acct(ctx, "conversion_absorbed"), credit=cost, cost_centre=wc.cost_centre),
        ],
    )
    conf = OperationConfirmation(
        tenant_id=ctx.tenant_id,
        work_order_id=wo.id,
        operation_id=op.id,
        date=on,
        qty_good=inp.qty_good,
        qty_scrap=inp.qty_scrap,
        scrap_reason=inp.scrap_reason,
        setup_hours=setup,
        run_hours=run,
        labour_cost=labour,
        overhead_cost=overhead,
        final=inp.final,
        operator=inp.operator,
        note=inp.note,
        journal_entry_id=jid,
        created_by=ctx.actor.key,
    )
    ctx.session.add(conf)
    op.qty_good += inp.qty_good
    op.qty_scrap += inp.qty_scrap
    op.actual_setup_hours += setup
    op.actual_run_hours += run
    op.cost += cost
    op.status = "done" if inp.final else "started"
    wo.conversion_cost += cost
    wo.scrap_qty += inp.qty_scrap
    wo.status = "in_progress"
    note = f"operation {op.seq} at {wc.code}: {st.fmt_qty(inp.qty_good)} good"
    if inp.qty_scrap:
        note += f", {st.fmt_qty(inp.qty_scrap)} scrapped ({inp.scrap_reason})"
    _log(ctx, wo, "confirm", on, qty=inp.qty_good, value=cost, journal_entry_id=jid, note=note)
    ctx.session.flush()
    return {
        "id": str(conf.id),
        "number": wo.number,
        "seq": op.seq,
        "status": op.status,
        "hours": setup + run,
        "cost": cost,
        "qty_good": op.qty_good,
        "wip": wo.wip,
    }


@command("mfg.cancel_confirmation", stage="commit", doc_type="work_order")
def cancel_confirmation(ctx: Ctx, inp: S.CancelConfirmation) -> dict[str, Any]:
    """Take back a confirmation booked in error: its quantity, hours and cost come out again."""
    from .commands import _date, _log

    mf.require_enabled(ctx)
    conf = ctx.session.get(OperationConfirmation, inp.confirmation_id)
    if conf is None or conf.cancels_id is not None:
        raise NotFound("confirmation not found")
    if ctx.session.execute(select(OperationConfirmation.id).where(OperationConfirmation.cancels_id == conf.id)).first():
        raise InvalidState("that confirmation is already cancelled")
    wo = _wo(ctx, conf.work_order_id)
    if wo.status not in ("released", "in_progress", "completed"):
        raise InvalidState(f"{wo.number} is {wo.status}")
    op = ctx.session.get(WorkOrderOperation, conf.operation_id)
    assert op is not None
    after = [o for o in wo.operations if o.seq > op.seq]
    passed_on = after[0].qty_good + after[0].qty_scrap if after else wo.qty_done
    if op.qty_good - conf.qty_good < passed_on:
        raise InvalidState(
            f"{st.fmt_qty(passed_on)} of operation {op.seq}'s good units have moved on; "
            "cancel the later confirmations or receipts first"
        )
    cost = conf.labour_cost + conf.overhead_cost
    if cost > wo.conversion_cost - wo.conversion_absorbed:
        raise InvalidState("those hours are already in finished goods, so the confirmation cannot be taken back")
    on = _date(ctx, wo, None)
    jid = None
    if conf.journal_entry_id:
        jid = gl.reverse(
            ctx, conf.journal_entry_id, on=on, memo=f"Cancelled confirmation on {wo.number}: {inp.reason}"
        ).id
    rev = OperationConfirmation(
        tenant_id=ctx.tenant_id,
        work_order_id=wo.id,
        operation_id=op.id,
        date=on,
        qty_good=-conf.qty_good,
        qty_scrap=-conf.qty_scrap,
        scrap_reason=conf.scrap_reason,
        setup_hours=-conf.setup_hours,
        run_hours=-conf.run_hours,
        labour_cost=-conf.labour_cost,
        overhead_cost=-conf.overhead_cost,
        note=inp.reason,
        cancels_id=conf.id,
        journal_entry_id=jid,
        created_by=ctx.actor.key,
    )
    ctx.session.add(rev)
    op.qty_good -= conf.qty_good
    op.qty_scrap -= conf.qty_scrap
    op.actual_setup_hours -= conf.setup_hours
    op.actual_run_hours -= conf.run_hours
    op.cost -= cost
    op.status = "started" if (op.qty_good or op.qty_scrap or op.cost) else "pending"
    wo.conversion_cost -= cost
    wo.scrap_qty -= conf.qty_scrap
    if wo.status == "completed" and wo.qty_done < wo.qty:
        wo.status = "in_progress"
    _log(ctx, wo, "confirm", on, qty=-conf.qty_good, value=-cost, journal_entry_id=jid, note=f"cancelled: {inp.reason}")
    ctx.session.flush()
    return {"number": wo.number, "seq": op.seq, "status": op.status, "wip": wo.wip}
