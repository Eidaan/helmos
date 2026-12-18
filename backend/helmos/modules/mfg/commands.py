"""Manufacturing commands.

Work order lifecycle: draft -> released -> in_progress -> completed -> closed, or cancelled
before anything has moved. Ledger postings (account keys from the chart of accounts mapping):

* Issue materials: Dr work in progress, Cr inventory (at the stock's cost)
* Return materials: Dr inventory, Cr work in progress (at the cost they went out at)
* Operation confirmed (routed orders): Dr work in progress, Cr conversion costs absorbed
  (the hours at the work centre's rates; see ``routing``)
* Finished goods: Dr inventory; Cr work in progress (the materials' share, and on a routed
  order the share of confirmed hours) and, without a routing, Cr conversion costs absorbed
  (the BOM's flat labour and overheads for this quantity)
* Close: what is left in work in progress goes to production variance

So the work-in-progress account always equals what open work orders hold.
"""

from __future__ import annotations

import uuid
from collections import Counter
from decimal import Decimal
from typing import Any

from sqlalchemy import select

from ...kernel.commands import command
from ...kernel.context import Ctx
from ...kernel.errors import InvalidInput, InvalidState, NotFound
from ...kernel.numbering import next_number
from ..inv import service as st
from ..inv.models import Warehouse
from ..ledger import service as gl
from ..o2c.models import Item, SalesOrder
from . import schemas as S
from . import service as mf
from .models import Bom, BomLine, ProductionLog, WorkOrder, WorkOrderMaterial

Z = Decimal("0")
HUNDRED = Decimal("100")


def _wo(ctx: Ctx, wo_id: uuid.UUID, *, lock: bool = False) -> WorkOrder:
    q = select(WorkOrder).where(WorkOrder.id == wo_id)
    if lock:
        q = q.with_for_update()
    wo = ctx.session.execute(q).scalar_one_or_none()
    if wo is None:
        raise NotFound("work order not found")
    return wo


def _item(ctx: Ctx, item_id: uuid.UUID) -> Item:
    it = ctx.session.get(Item, item_id)
    assert it is not None
    return it


def _wh(ctx: Ctx, wid: uuid.UUID) -> Warehouse:
    wh = ctx.session.get(Warehouse, wid)
    if wh is None:
        raise InvalidState("the work order's warehouse no longer exists")
    return wh


def _date(ctx: Ctx, wo: WorkOrder, on: Any) -> Any:
    on = on or ctx.today
    if on > ctx.today:
        raise InvalidInput("production cannot be booked in the future")
    if on < wo.date:
        raise InvalidInput(f"{wo.number} starts on {wo.date.isoformat()}; book this on or after that")
    return on


def _log(ctx: Ctx, wo: WorkOrder, kind: str, on: Any, *, add: bool = True, **kw: Any) -> ProductionLog:
    """A production log row. The table is append-only, so rows that wait for their journal
    entry are built with ``add=False`` and added once the entry is posted."""
    row = ProductionLog(
        tenant_id=ctx.tenant_id, work_order_id=wo.id, kind=kind, date=on, created_by=ctx.actor.key, **kw
    )
    if add:
        ctx.session.add(row)
    return row


def _post(ctx: Ctx, wo: WorkOrder, on: Any, memo: str, lines: list[gl.Line]) -> uuid.UUID | None:
    if sum((ln.debit for ln in lines), Z) == 0:
        return None
    je = gl.post(ctx, on=on, memo=memo, lines=lines, source_type="work_order", source_id=str(wo.id))
    return je.id


def _acct(ctx: Ctx, key: str) -> str:
    return ctx.config.coa.mapping[key]


# ------------------------------------------------------------------ bills of materials


@command("mfg.create_bom", stage="draft", doc_type="bom")
def create_bom(ctx: Ctx, inp: S.CreateBom) -> dict[str, Any]:
    """Create a bill of materials: the components and conversion cost that make an item."""
    mf.require_enabled(ctx)
    item = st.item_by_ref(ctx, inp.item_id, inp.sku)
    if not item.is_stock_item:
        raise InvalidInput(f"{item.sku} is not a stocked item, so it cannot be made into stock")
    comps: list[tuple[Item, S.BomLineIn]] = []
    for i, ln in enumerate(inp.lines, start=1):
        c = st.item_by_ref(ctx, ln.item_id, ln.sku)
        if c.id == item.id:
            raise InvalidInput(f"line {i}: {item.sku} cannot be a component of itself")
        if not c.is_stock_item:
            raise InvalidInput(f"line {i}: {c.sku} is not a stocked item")
        comps.append((c, ln))
    if any(n > 1 for n in Counter(c.id for c, _ in comps).values()):
        raise InvalidInput("each component can appear only once; combine the lines")
    mf.check_no_cycle(ctx, item.id, [c.id for c, _ in comps])
    code = inp.code or next_number(ctx, "bom")
    if ctx.session.execute(select(Bom.id).where(Bom.code == code)).first():
        raise InvalidState(f"BOM {code} already exists")
    current = mf.default_bom(ctx, item.id)
    make_default = inp.make_default if inp.make_default is not None else current is None
    if make_default and current is not None:
        current.is_default = False
    b = Bom(
        tenant_id=ctx.tenant_id,
        code=code,
        item_id=item.id,
        output_qty=inp.output_qty,
        conversion_cost=inp.conversion_cost,
        is_default=make_default,
        notes=inp.notes,
        created_by=ctx.actor.key,
    )
    for i, (c, ln) in enumerate(comps, start=1):
        b.lines.append(BomLine(tenant_id=ctx.tenant_id, line_no=i, item_id=c.id, qty=ln.qty, scrap_pct=ln.scrap_pct))
    ctx.session.add(b)
    ctx.session.flush()
    if inp.operations:
        from .routing import build_operations

        build_operations(ctx, b, inp.operations)
        ctx.session.flush()
    roll = mf.roll_up(ctx, b)
    return {
        "id": str(b.id),
        "code": b.code,
        "item": item.sku,
        "is_default": b.is_default,
        "unit_cost": roll.unit_cost,
        "missing_costs": roll.missing,
    }


@command("mfg.set_bom_status", stage="commit", doc_type="bom")
def set_bom_status(ctx: Ctx, inp: S.SetBomStatus) -> dict[str, Any]:
    """Make a BOM its item's default, or retire it. Work orders already made keep their BOM."""
    mf.require_enabled(ctx)
    b = mf.bom(ctx, inp.code)
    if inp.is_active is not None:
        b.is_active = inp.is_active
        if not inp.is_active:
            b.is_default = False
    if inp.is_default:
        if not b.is_active:
            raise InvalidState(f"BOM {b.code} is retired; make it active first")
        cur = mf.default_bom(ctx, b.item_id)
        if cur is not None and cur.id != b.id:
            cur.is_default = False
            ctx.session.flush()
        b.is_default = True
    elif inp.is_default is False:
        b.is_default = False
    ctx.session.flush()
    return {"code": b.code, "is_default": b.is_default, "is_active": b.is_active}


# ------------------------------------------------------------------ work orders


@command("mfg.create_work_order", stage="draft", doc_type="work_order")
def create_work_order(ctx: Ctx, inp: S.CreateWorkOrder) -> dict[str, Any]:
    """Plan to make a quantity of an item from its bill of materials. Nothing moves yet."""
    mf.require_enabled(ctx)
    item = st.item_by_ref(ctx, inp.item_id, inp.sku)
    b = mf.bom_for(ctx, item, inp.bom)
    on = inp.date or ctx.today
    if inp.due_date and inp.due_date < on:
        raise InvalidInput("the due date is before the start date")
    src = mf.warehouse_or_default(ctx, inp.materials_warehouse, "materials")
    dst = mf.warehouse_or_default(ctx, inp.finished_warehouse, "finished")
    if inp.sales_order_id is not None:
        so = ctx.session.get(SalesOrder, inp.sales_order_id)
        if so is None:
            raise InvalidInput("sales order not found")
        if so.status in ("cancelled", "draft"):
            raise InvalidState(f"sales order {so.number} is {so.status}")
    wo = WorkOrder(
        tenant_id=ctx.tenant_id,
        number=next_number(ctx, "work_order", on),
        bom_id=b.id,
        item_id=item.id,
        qty=inp.qty,
        date=on,
        due_date=inp.due_date,
        materials_warehouse_id=src.id,
        finished_warehouse_id=dst.id,
        sales_order_id=inp.sales_order_id,
        notes=inp.notes,
        created_by=ctx.actor.key,
    )
    from .routing import copy_routing

    planned = Z
    for i, (comp_id, q) in enumerate(mf.needs(b, inp.qty), start=1):
        uc, _ = mf.unit_cost(ctx, _item(ctx, comp_id))
        wo.materials.append(
            WorkOrderMaterial(tenant_id=ctx.tenant_id, line_no=i, item_id=comp_id, required_qty=q, planned_rate=uc or Z)
        )
        planned += st.money((uc or Z) * q)
    wo.planned_material = planned
    wo.planned_conversion = copy_routing(ctx, wo, b) if b.operations else mf.conversion_for(ctx, b, inp.qty)
    ctx.session.add(wo)
    ctx.session.flush()
    return {
        "id": str(wo.id),
        "number": wo.number,
        "item": item.sku,
        "qty": wo.qty,
        "bom": b.code,
        "status": wo.status,
        "shortages": shortages(ctx, wo),
    }


def shortages(ctx: Ctx, wo: WorkOrder) -> list[dict[str, Any]]:
    """Components the materials warehouse cannot cover for what the order still needs."""
    src = _wh(ctx, wo.materials_warehouse_id)
    out = []
    for m in wo.materials:
        left = m.required_qty - m.issued_qty
        if left <= 0:
            continue
        it = _item(ctx, m.item_id)
        have = st.available(ctx, it, src)
        if have < left:
            out.append({"sku": it.sku, "name": it.name, "needed": left, "available": have, "short": left - have})
    return out


def _release_title(ctx: Ctx, inp: S.WorkOrderRef) -> str:
    wo = _wo(ctx, inp.work_order_id)
    return f"Release {wo.number}: {st.fmt_qty(wo.qty)} {_item(ctx, wo.item_id).sku}"


@command("mfg.release_work_order", stage="commit", doc_type="work_order", title=_release_title)
def release_work_order(ctx: Ctx, inp: S.WorkOrderRef) -> dict[str, Any]:
    """Firm up a draft work order so materials can be issued against it."""
    mf.require_enabled(ctx)
    wo = _wo(ctx, inp.work_order_id, lock=True)
    if wo.status != "draft":
        raise InvalidState(f"{wo.number} is {wo.status}")
    from .routing import refresh_rates

    refresh_rates(ctx, wo)
    wo.status = "released"
    return {"number": wo.number, "status": wo.status, "shortages": shortages(ctx, wo)}


def _material(ctx: Ctx, wo: WorkOrder, ln: S.MaterialQty) -> tuple[WorkOrderMaterial, Item]:
    it = st.item_by_ref(ctx, ln.item_id, ln.sku)
    for m in wo.materials:
        if m.item_id == it.id:
            return m, it
    raise InvalidInput(f"{it.sku} is not a material of {wo.number}")


def _issue(
    ctx: Ctx, wo: WorkOrder, picks: list[tuple[WorkOrderMaterial, Item, Decimal, str | None]], on: Any
) -> Decimal:
    """Issue components into work in progress; returns the value issued."""
    src = _wh(ctx, wo.materials_warehouse_id)
    allow = Decimal("1") + ctx.config.manufacturing.over_issue_pct / HUNDRED
    total = Z
    logs: list[ProductionLog] = []
    for m, it, q, batch_no in picks:
        cap = mf.qty3(m.required_qty * allow)
        if m.issued_qty + q > cap:
            raise InvalidState(
                f"{wo.number} needs {st.fmt_qty(m.required_qty)} {it.uom} of {it.sku}; issuing "
                f"{st.fmt_qty(m.issued_qty + q)} goes past the {ctx.config.manufacturing.over_issue_pct}% allowance"
            )
        bid = None
        if batch_no:
            bt = st.batch(ctx, it, batch_no)
            if bt is None:
                raise InvalidInput(f"no batch {batch_no} of {it.sku}")
            bid = bt.id
        moves = st.issue(ctx, on=on, item=it, wh=src, qty=q, src=st.Source("work_order", wo.id, m.id), batch_id=bid)
        value = -sum((mv.value for mv in moves), Z)
        m.issued_qty += q
        m.issued_value += value
        total += value
        logs.append(_log(ctx, wo, "issue", on, add=False, item_id=it.id, qty=q, value=value, batch_no=batch_no))
    if total:
        jid = _post(
            ctx,
            wo,
            on,
            f"Materials issued to {wo.number}",
            [gl.Line(_acct(ctx, "wip"), debit=total), gl.Line(_acct(ctx, "inventory"), credit=total)],
        )
        for row in logs:
            row.journal_entry_id = jid
    ctx.session.add_all(logs)
    wo.material_cost += total
    if wo.status == "released":
        wo.status = "in_progress"
    ctx.session.flush()
    return total


def _issue_value(ctx: Ctx, inp: S.IssueMaterials) -> Decimal | None:
    wo = _wo(ctx, inp.work_order_id)
    src = ctx.session.get(Warehouse, wo.materials_warehouse_id)
    if src is None:
        return None
    total = Z
    for _m, it, q, _ in _issue_picks(ctx, wo, inp):
        total += st.estimate_issue(ctx, it, src, q)
    return total


def _issue_picks(
    ctx: Ctx, wo: WorkOrder, inp: S.IssueMaterials
) -> list[tuple[WorkOrderMaterial, Item, Decimal, str | None]]:
    if inp.lines is None:
        return [
            (m, _item(ctx, m.item_id), m.required_qty - m.issued_qty, None)
            for m in wo.materials
            if m.required_qty > m.issued_qty
        ]
    picks = []
    for ln in inp.lines:
        m, it = _material(ctx, wo, ln)
        picks.append((m, it, ln.qty, ln.batch_no))
    if any(n > 1 for n in Counter((m.id, b) for m, _, _, b in picks).values()):
        raise InvalidInput("each material (and batch) can appear only once; combine the lines")
    return picks


@command(
    "mfg.issue_materials",
    stage="commit",
    doc_type="work_order",
    amount=_issue_value,
    rule_vars=lambda ctx, inp: {"value": _issue_value(ctx, inp) or Z},
)
def issue_materials(ctx: Ctx, inp: S.IssueMaterials) -> dict[str, Any]:
    """Move components from the materials warehouse into work in progress."""
    mf.require_enabled(ctx)
    wo = _wo(ctx, inp.work_order_id, lock=True)
    if wo.status not in ("released", "in_progress"):
        raise InvalidState(f"{wo.number} is {wo.status}; release it before issuing materials")
    on = _date(ctx, wo, inp.date)
    picks = _issue_picks(ctx, wo, inp)
    if not picks:
        raise InvalidState(f"{wo.number} already has every material it needs")
    value = _issue(ctx, wo, picks, on)
    return {"number": wo.number, "status": wo.status, "issued_value": value, "wip": wo.wip}


@command("mfg.return_materials", stage="commit", doc_type="work_order")
def return_materials(ctx: Ctx, inp: S.ReturnMaterials) -> dict[str, Any]:
    """Bring unused components back to the materials warehouse at the cost they went out at."""
    mf.require_enabled(ctx)
    wo = _wo(ctx, inp.work_order_id, lock=True)
    if wo.status not in ("in_progress", "completed"):
        raise InvalidState(f"{wo.number} is {wo.status}; nothing to return")
    on = _date(ctx, wo, inp.date)
    src = _wh(ctx, wo.materials_warehouse_id)
    total = Z
    logs: list[ProductionLog] = []
    for ln in inp.lines:
        m, it = _material(ctx, wo, ln)
        if ln.qty > m.issued_qty:
            raise InvalidState(f"only {st.fmt_qty(m.issued_qty)} {it.uom} of {it.sku} was issued to {wo.number}")
        value = m.issued_value if ln.qty == m.issued_qty else st.money(m.issued_value / m.issued_qty * ln.qty)
        bid = None
        if it.has_batch:
            if not ln.batch_no:
                raise InvalidInput(f"{it.sku} is tracked by batch; say which batch comes back")
            bt = st.batch(ctx, it, ln.batch_no)
            if bt is None:
                raise InvalidInput(f"no batch {ln.batch_no} of {it.sku}")
            bid = bt.id
        st.receive(
            ctx,
            on=on,
            item=it,
            wh=src,
            qty=ln.qty,
            rate=Z,
            value=value,
            src=st.Source("work_order", wo.id, m.id),
            batch_id=bid,
        )
        m.issued_qty -= ln.qty
        m.issued_value -= value
        total += value
        logs.append(
            _log(ctx, wo, "return", on, add=False, item_id=it.id, qty=ln.qty, value=value, batch_no=ln.batch_no)
        )
    jid = _post(
        ctx,
        wo,
        on,
        f"Materials returned from {wo.number}",
        [gl.Line(_acct(ctx, "inventory"), debit=total), gl.Line(_acct(ctx, "wip"), credit=total)],
    )
    for row in logs:
        row.journal_entry_id = jid
    ctx.session.add_all(logs)
    wo.material_cost -= total
    ctx.session.flush()
    return {"number": wo.number, "returned_value": total, "wip": wo.wip}


def _complete_title(ctx: Ctx, inp: S.CompleteWorkOrder) -> str:
    wo = _wo(ctx, inp.work_order_id)
    return f"Finish {st.fmt_qty(inp.qty)} {_item(ctx, wo.item_id).sku} on {wo.number}"


@command("mfg.complete_work_order", stage="commit", doc_type="work_order", title=_complete_title)
def complete_work_order(ctx: Ctx, inp: S.CompleteWorkOrder) -> dict[str, Any]:
    """Receive finished goods at the cost of their materials plus conversion."""
    mf.require_enabled(ctx)
    wo = _wo(ctx, inp.work_order_id, lock=True)
    if wo.status not in ("released", "in_progress"):
        raise InvalidState(f"{wo.number} is {wo.status}")
    on = _date(ctx, wo, inp.date)
    item = _item(ctx, wo.item_id)
    remaining = wo.qty - wo.qty_done
    if inp.qty > remaining:
        raise InvalidState(
            f"{wo.number} has {st.fmt_qty(remaining)} {item.uom} left to make; "
            "finish that and raise another work order for the rest"
        )
    if wo.routed:
        last = wo.operations[-1]
        ready = last.qty_good - wo.qty_done
        if inp.qty > ready:
            raise InvalidState(
                f"the last operation ({last.seq}) on {wo.number} has passed {st.fmt_qty(max(ready, Z))} "
                f"{item.uom} as good and not yet received; confirm it first"
            )
    if item.has_batch and not inp.batch_no:
        raise InvalidInput(f"{item.sku} is tracked by batch; give the batch number of what was made")
    if not item.has_batch and inp.batch_no:
        raise InvalidInput(f"{item.sku} is not tracked by batch")
    backflushed = Z
    if ctx.config.manufacturing.backflush:
        picks = []
        done_after = wo.qty_done + inp.qty
        for m in wo.materials:
            due = mf.qty3(m.required_qty * done_after / wo.qty)
            if due > m.issued_qty:
                picks.append((m, _item(ctx, m.item_id), due - m.issued_qty, None))
        if picks:
            backflushed = _issue(ctx, wo, picks, on)
    elif any(m.issued_qty == 0 for m in wo.materials):
        raise InvalidState(f"issue the materials to {wo.number} first (backflush is off)")
    b = ctx.session.get(Bom, wo.bom_id)
    assert b is not None
    wip_left = wo.material_cost - wo.material_absorbed
    material = wip_left if inp.qty == remaining else st.money(wip_left * inp.qty / remaining)
    if wo.routed:
        # The confirmed hours for this quantity: all of them once the last unit is in.
        hours_left = wo.conversion_cost - wo.conversion_absorbed
        conversion = hours_left if inp.qty == remaining else st.money(hours_left * inp.qty / remaining)
    else:
        conversion = st.money(b.conversion_cost * inp.qty / b.output_qty)
    value = material + conversion
    bt = (
        st.ensure_batch(ctx, item, inp.batch_no, on=on, mfg=inp.mfg_date or on, expiry=inp.expiry_date)
        if inp.batch_no
        else None
    )
    dst = _wh(ctx, wo.finished_warehouse_id)
    st.receive(
        ctx,
        on=on,
        item=item,
        wh=dst,
        qty=inp.qty,
        rate=Z,
        value=value,
        src=st.Source("work_order", wo.id),
        batch_id=bt.id if bt else None,
    )
    jid = _post(
        ctx,
        wo,
        on,
        f"Finished goods from {wo.number}",
        (
            [gl.Line(_acct(ctx, "inventory"), debit=value), gl.Line(_acct(ctx, "wip"), credit=value)]
            if wo.routed
            else [
                gl.Line(_acct(ctx, "inventory"), debit=value),
                gl.Line(_acct(ctx, "wip"), credit=material),
                gl.Line(_acct(ctx, "conversion_absorbed"), credit=conversion),
            ]
        ),
    )
    _log(ctx, wo, "finish", on, item_id=item.id, qty=inp.qty, value=value, batch_no=inp.batch_no, journal_entry_id=jid)
    wo.qty_done += inp.qty
    wo.material_absorbed += material
    wo.conversion_absorbed += conversion
    wo.status = "completed" if wo.qty_done == wo.qty else "in_progress"
    ctx.session.flush()
    return {
        "number": wo.number,
        "status": wo.status,
        "qty_done": wo.qty_done,
        "value": value,
        "unit_cost": st.unit(value / inp.qty),
        "backflushed_value": backflushed,
        "wip": wo.wip,
    }


def _close_vars(ctx: Ctx, inp: S.CloseWorkOrder) -> dict[str, Any]:
    wo = _wo(ctx, inp.work_order_id)
    return {"variance": wo.wip, "qty_short": wo.qty - wo.qty_done}


@command(
    "mfg.close_work_order",
    stage="commit",
    doc_type="work_order",
    rule_vars=_close_vars,
    amount=lambda ctx, inp: abs(_close_vars(ctx, inp)["variance"]),
)
def close_work_order(ctx: Ctx, inp: S.CloseWorkOrder) -> dict[str, Any]:
    """Close a work order; any cost left in work in progress becomes a production variance."""
    mf.require_enabled(ctx)
    wo = _wo(ctx, inp.work_order_id, lock=True)
    if wo.status not in ("released", "in_progress", "completed"):
        raise InvalidState(f"{wo.number} is {wo.status}")
    on = _date(ctx, wo, inp.date)
    variance = wo.wip
    jid = None
    if variance:
        jid = st.post_cost(
            ctx,
            on=on,
            memo=f"Production variance on closing {wo.number}",
            debit="production_variance",
            credit="wip",
            amount=variance,
            source_type="work_order",
            source_id=str(wo.id),
        )
    _log(ctx, wo, "close", on, value=variance, journal_entry_id=jid, note=inp.reason)
    wo.variance = variance
    wo.status = "closed"
    wo.closed_at = ctx.now
    ctx.session.flush()
    return {"number": wo.number, "status": wo.status, "variance": variance, "qty_done": wo.qty_done}


@command("mfg.cancel_work_order", stage="commit", doc_type="work_order")
def cancel_work_order(ctx: Ctx, inp: S.CancelWorkOrder) -> dict[str, Any]:
    """Cancel a work order before any material has been issued or anything finished."""
    mf.require_enabled(ctx)
    wo = _wo(ctx, inp.work_order_id, lock=True)
    if wo.status not in ("draft", "released"):
        raise InvalidState(f"{wo.number} is {wo.status}; close it instead")
    if ctx.session.execute(select(ProductionLog.id).where(ProductionLog.work_order_id == wo.id).limit(1)).first():
        raise InvalidState(f"{wo.number} has production booked; close it instead")
    wo.status = "cancelled"
    wo.notes = (wo.notes + "\n" if wo.notes else "") + f"Cancelled: {inp.reason}"
    wo.closed_at = ctx.now
    return {"number": wo.number, "status": wo.status}
