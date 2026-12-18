"""Manufacturing reads: BOMs with their cost and routing, work centres and their load, work orders
with their operations and cost comparison, the production plan and the WIP check."""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select

from ...kernel.context import Ctx
from ...kernel.errors import NotFound
from ..inv import service as st
from ..inv.models import Warehouse
from ..ledger import service as gl
from ..o2c.models import Customer, Item, SalesOrder, SalesOrderLine
from . import service as mf
from .models import (
    Bom,
    BomOperation,
    OperationConfirmation,
    ProductionLog,
    WorkCentre,
    WorkOrder,
    WorkOrderOperation,
)

Z = Decimal("0")


def _items(ctx: Ctx, ids: set[uuid.UUID]) -> dict[uuid.UUID, Item]:
    if not ids:
        return {}
    return {i.id: i for i in ctx.session.execute(select(Item).where(Item.id.in_(ids))).scalars()}


def _whs(ctx: Ctx) -> dict[uuid.UUID, str]:
    return dict(ctx.session.execute(select(Warehouse.id, Warehouse.code)).all())


# ------------------------------------------------------------------ BOMs


def list_boms(ctx: Ctx, *, item: str | None = None, include_inactive: bool = False) -> list[dict[str, Any]]:
    q = select(Bom).order_by(Bom.code)
    if not include_inactive:
        q = q.where(Bom.is_active.is_(True))
    boms = list(ctx.session.execute(q).scalars())
    items = _items(ctx, {b.item_id for b in boms})
    if item:
        boms = [b for b in boms if items[b.item_id].sku == item]
    used = dict(
        ctx.session.execute(
            select(WorkOrder.bom_id, func.count()).where(WorkOrder.status != "cancelled").group_by(WorkOrder.bom_id)
        ).all()
    )
    out = []
    for b in boms:
        roll = mf.roll_up(ctx, b)
        it = items[b.item_id]
        out.append(
            {
                "id": str(b.id),
                "code": b.code,
                "item": {"sku": it.sku, "name": it.name, "uom": it.uom},
                "output_qty": b.output_qty,
                "components": len(b.lines),
                "conversion_cost": b.conversion_cost,
                "conversion_per_unit": roll.conversion,
                "operations": len(b.operations),
                "unit_cost": roll.unit_cost,
                "missing_costs": roll.missing,
                "is_default": b.is_default,
                "is_active": b.is_active,
                "work_orders": used.get(b.id, 0),
            }
        )
    return out


def bom_detail(ctx: Ctx, code: str) -> dict[str, Any]:
    b = mf.bom(ctx, code)
    it = ctx.session.get(Item, b.item_id)
    assert it is not None
    roll = mf.roll_up(ctx, b)
    comps = _items(ctx, {ln.item_id for ln in b.lines})
    where_used = []
    for parent in ctx.session.execute(select(Bom).where(Bom.is_active.is_(True))).scalars():
        if any(ln.item_id == b.item_id for ln in parent.lines):
            p_it = ctx.session.get(Item, parent.item_id)
            where_used.append({"code": parent.code, "sku": p_it.sku if p_it else "", "is_default": parent.is_default})
    price = it.rate
    wcs = {w.id: w for w in ctx.session.execute(select(WorkCentre)).scalars()}
    operations = []
    for op in b.operations:
        wc = wcs[op.work_centre_id]
        setup, run = mf.op_hours(op, b.output_qty)
        operations.append(
            {
                "seq": op.seq,
                "work_centre": wc.code,
                "work_centre_name": wc.name,
                "description": op.description,
                "setup_minutes": op.setup_minutes,
                "run_minutes": op.run_minutes,
                "rate": wc.rate,
                "hours": setup + run,
                "cost": st.money((setup + run) * wc.rate),
            }
        )
    return {
        "id": str(b.id),
        "code": b.code,
        "item": {"sku": it.sku, "name": it.name, "uom": it.uom, "rate": it.rate},
        "output_qty": b.output_qty,
        "conversion_cost": b.conversion_cost,
        "is_default": b.is_default,
        "is_active": b.is_active,
        "notes": b.notes,
        "created_by": b.created_by,
        "created_at": b.created_at,
        "lines": [
            {
                "line_no": ln.line_no,
                "sku": comps[ln.item_id].sku,
                "name": comps[ln.item_id].name,
                "uom": comps[ln.item_id].uom,
                "qty": ln.qty,
                "scrap_pct": ln.scrap_pct,
                "has_bom": mf.default_bom(ctx, ln.item_id) is not None,
            }
            for ln in b.lines
        ],
        "cost": {
            "material_per_unit": roll.material,
            "conversion_per_unit": roll.conversion,
            "unit_cost": roll.unit_cost,
            "selling_price": price,
            "margin_pct": (
                round((price - roll.unit_cost) / price * 100, 1) if roll.unit_cost is not None and price else None
            ),
            "missing": roll.missing,
            "tree": [c.to_dict() for c in roll.lines],
        },
        "where_used": where_used,
        "operations": operations,
    }


# ------------------------------------------------------------------ work orders


def _wo_row(wo: WorkOrder, items: dict[uuid.UUID, Item], so_numbers: dict[uuid.UUID, str], today: date) -> dict:
    it = items[wo.item_id]
    late = wo.due_date is not None and wo.due_date < today and wo.status in mf.OPEN
    return {
        "id": str(wo.id),
        "number": wo.number,
        "item": {"sku": it.sku, "name": it.name, "uom": it.uom},
        "qty": wo.qty,
        "qty_done": wo.qty_done,
        "status": wo.status,
        "date": wo.date,
        "due_date": wo.due_date,
        "late": late,
        "sales_order": so_numbers.get(wo.sales_order_id) if wo.sales_order_id else None,
        "wip": wo.wip,
        "finished_value": wo.material_absorbed + wo.conversion_absorbed,
        "variance": wo.variance,
        "routed": wo.routed,
        "scrap_qty": wo.scrap_qty,
        "operation": _current_op(wo),
    }


def _current_op(wo: WorkOrder) -> str | None:
    """Where a routed order stands: the first operation not yet finished."""
    if not wo.routed or wo.status not in mf.OPEN:
        return None
    for op in wo.operations:
        if op.status != "done":
            return f"{op.seq} {op.description}"
    return "all operations done"


def list_work_orders(ctx: Ctx, *, status: str | None = None, item: str | None = None, limit: int = 200) -> list:
    q = select(WorkOrder).order_by(WorkOrder.date.desc(), WorkOrder.number.desc()).limit(limit)
    if status == "open":
        q = q.where(WorkOrder.status.in_(mf.OPEN))
    elif status:
        q = q.where(WorkOrder.status == status)
    wos = list(ctx.session.execute(q).scalars())
    items = _items(ctx, {w.item_id for w in wos})
    if item:
        wos = [w for w in wos if items[w.item_id].sku == item]
    so_ids = {w.sales_order_id for w in wos if w.sales_order_id}
    so_numbers = (
        dict(ctx.session.execute(select(SalesOrder.id, SalesOrder.number).where(SalesOrder.id.in_(so_ids))).all())
        if so_ids
        else {}
    )
    return [_wo_row(w, items, so_numbers, ctx.today) for w in wos]


def get_work_order(ctx: Ctx, wo_id: uuid.UUID) -> dict[str, Any]:
    wo = ctx.session.get(WorkOrder, wo_id)
    if wo is None:
        raise NotFound("work order not found")
    from .commands import shortages

    items = _items(ctx, {wo.item_id} | {m.item_id for m in wo.materials})
    logs = list(
        ctx.session.execute(
            select(ProductionLog)
            .where(ProductionLog.work_order_id == wo.id)
            .order_by(ProductionLog.created_at, ProductionLog.id)
        ).scalars()
    )
    items.update(_items(ctx, {lg.item_id for lg in logs if lg.item_id} - set(items)))
    whs = _whs(ctx)
    src = ctx.session.get(Warehouse, wo.materials_warehouse_id)
    b = ctx.session.get(Bom, wo.bom_id)
    so = ctx.session.get(SalesOrder, wo.sales_order_id) if wo.sales_order_id else None
    cust = ctx.session.get(Customer, so.customer_id) if so else None
    row = _wo_row(wo, items, {so.id: so.number} if so else {}, ctx.today)
    conv_planned = wo.planned_conversion
    material_planned = wo.planned_material
    mats = []
    for m in wo.materials:
        it = items[m.item_id]
        mats.append(
            {
                "sku": it.sku,
                "name": it.name,
                "uom": it.uom,
                "required_qty": m.required_qty,
                "issued_qty": m.issued_qty,
                "issued_value": m.issued_value,
                "left_qty": max(m.required_qty - m.issued_qty, Z),
                "available": st.available(ctx, it, src) if src else Z,
                "has_batch": it.has_batch,
            }
        )
    return row | {
        "bom": b.code if b else None,
        "materials_warehouse": whs.get(wo.materials_warehouse_id),
        "finished_warehouse": whs.get(wo.finished_warehouse_id),
        "sales_order_id": str(so.id) if so else None,
        "customer": cust.name if cust else None,
        "notes": wo.notes,
        "created_by": wo.created_by,
        "created_at": wo.created_at,
        "closed_at": wo.closed_at,
        "has_batch": items[wo.item_id].has_batch,
        "materials": mats,
        "shortages": shortages(ctx, wo) if wo.status in mf.OPEN else [],
        "cost": {
            "planned_material": material_planned,
            "planned_conversion": conv_planned,
            "planned_total": material_planned + conv_planned,
            "material_issued": wo.material_cost,
            "material_absorbed": wo.material_absorbed,
            "conversion_confirmed": wo.conversion_cost,
            "conversion_absorbed": wo.conversion_absorbed,
            "wip": wo.wip,
            "variance": wo.variance,
            "unit_cost": (
                st.unit((wo.material_absorbed + wo.conversion_absorbed) / wo.qty_done) if wo.qty_done else None
            ),
        },
        "operations": _operations(ctx, wo),
        "confirmations": _confirmations(ctx, wo),
        "comparison": comparison(ctx, wo, items),
        "log": [
            {
                "kind": lg.kind,
                "date": lg.date,
                "sku": items[lg.item_id].sku if lg.item_id else None,
                "qty": lg.qty,
                "value": lg.value,
                "batch_no": lg.batch_no,
                "journal_entry_id": str(lg.journal_entry_id) if lg.journal_entry_id else None,
                "note": lg.note,
                "by": lg.created_by,
                "at": lg.created_at,
            }
            for lg in logs
        ],
    }


def _remaining_hours(wo: WorkOrder, op: WorkOrderOperation) -> Decimal:
    """Standard hours still to run on an operation: setup if not started, and the units left."""
    if op.status == "done" or wo.qty <= 0:
        return Z
    units_left = max(wo.qty - op.qty_good - op.qty_scrap, Z)
    setup = op.setup_hours if op.actual_setup_hours == 0 and op.qty_good == 0 and op.qty_scrap == 0 else Z
    return (setup + op.run_hours * units_left / wo.qty).quantize(mf.MILLI)


def _operations(ctx: Ctx, wo: WorkOrder) -> list[dict[str, Any]]:
    wcs = {w.id: w for w in ctx.session.execute(select(WorkCentre)).scalars()}
    out = []
    prev_good = wo.qty
    for op in wo.operations:
        wc = wcs[op.work_centre_id]
        out.append(
            {
                "id": str(op.id),
                "seq": op.seq,
                "work_centre": wc.code,
                "work_centre_name": wc.name,
                "description": op.description,
                "status": op.status,
                "planned_setup_hours": op.setup_hours,
                "planned_run_hours": op.run_hours,
                "planned_hours": op.planned_hours,
                "rate": op.rate,
                "planned_cost": st.money(op.planned_hours * op.rate),
                "qty_good": op.qty_good,
                "qty_scrap": op.qty_scrap,
                "ready_qty": max(prev_good - op.qty_good - op.qty_scrap, Z),
                "actual_setup_hours": op.actual_setup_hours,
                "actual_run_hours": op.actual_run_hours,
                "actual_hours": op.actual_setup_hours + op.actual_run_hours,
                "cost": op.cost,
                "remaining_hours": _remaining_hours(wo, op),
                "standard_run_hours_per_unit": (op.run_hours / wo.qty).quantize(Decimal("0.0001")) if wo.qty else Z,
            }
        )
        prev_good = op.qty_good
    return out


def _confirmations(ctx: Ctx, wo: WorkOrder) -> list[dict[str, Any]]:
    rows = list(
        ctx.session.execute(
            select(OperationConfirmation)
            .where(OperationConfirmation.work_order_id == wo.id)
            .order_by(OperationConfirmation.created_at, OperationConfirmation.id)
        ).scalars()
    )
    cancelled = {r.cancels_id for r in rows if r.cancels_id}
    seqs = {op.id: op.seq for op in wo.operations}
    return [
        {
            "id": str(r.id),
            "seq": seqs.get(r.operation_id),
            "date": r.date,
            "qty_good": r.qty_good,
            "qty_scrap": r.qty_scrap,
            "scrap_reason": r.scrap_reason,
            "hours": r.setup_hours + r.run_hours,
            "setup_hours": r.setup_hours,
            "run_hours": r.run_hours,
            "cost": r.labour_cost + r.overhead_cost,
            "final": r.final,
            "operator": r.operator,
            "note": r.note,
            "is_cancellation": r.cancels_id is not None,
            "cancelled": r.id in cancelled,
            "journal_entry_id": str(r.journal_entry_id) if r.journal_entry_id else None,
            "by": r.created_by,
            "at": r.created_at,
        }
        for r in rows
    ]


def comparison(ctx: Ctx, wo: WorkOrder, items: dict[uuid.UUID, Item]) -> dict[str, Any]:
    """Planned, target and actual cost, line by line.

    Planned is the whole order at the costs when it was raised. Target is the planned cost of
    what has been finished so far (setup counted once). Variance is actual less target, split
    for materials into quantity (used more or less than the BOM allows) and price (the stock
    cost more or less than planned), and for operations into efficiency (hours above or below
    standard).
    """
    share = wo.qty_done / wo.qty if wo.qty else Z
    rows: list[dict[str, Any]] = []
    for m in wo.materials:
        it = items[m.item_id]
        target_qty = mf.qty3(m.required_qty * share)
        planned = st.money(m.required_qty * m.planned_rate)
        target = st.money(target_qty * m.planned_rate)
        qty_var = st.money((m.issued_qty - target_qty) * m.planned_rate)
        price_var = m.issued_value - st.money(m.issued_qty * m.planned_rate)
        rows.append(
            {
                "kind": "material",
                "label": f"{it.sku} {it.name}",
                "uom": it.uom,
                "planned_qty": m.required_qty,
                "target_qty": target_qty,
                "actual_qty": m.issued_qty,
                "planned": planned,
                "target": target,
                "actual": m.issued_value,
                "variance": m.issued_value - target,
                "quantity_variance": qty_var,
                "price_variance": price_var,
            }
        )
    if wo.routed:
        wcs = {w.id: w for w in ctx.session.execute(select(WorkCentre)).scalars()}
        for op in wo.operations:
            target_hours = (op.setup_hours + op.run_hours * share).quantize(mf.MILLI) if share else Z
            target = st.money(target_hours * op.rate)
            actual_hours = op.actual_setup_hours + op.actual_run_hours
            rows.append(
                {
                    "kind": "operation",
                    "label": f"{op.seq} {op.description} at {wcs[op.work_centre_id].code}",
                    "uom": "hours",
                    "planned_qty": op.planned_hours,
                    "target_qty": target_hours,
                    "actual_qty": actual_hours,
                    "planned": st.money(op.planned_hours * op.rate),
                    "target": target,
                    "actual": op.cost,
                    "variance": op.cost - target,
                    "efficiency_variance": st.money((actual_hours - target_hours) * op.rate),
                }
            )
    else:
        target = st.money(wo.planned_conversion * share)
        rows.append(
            {
                "kind": "conversion",
                "label": "Labour and overheads from the BOM",
                "uom": None,
                "planned_qty": None,
                "target_qty": None,
                "actual_qty": None,
                "planned": wo.planned_conversion,
                "target": target,
                "actual": wo.conversion_absorbed,
                "variance": wo.conversion_absorbed - target,
            }
        )
    planned = sum((r["planned"] for r in rows), Z)
    target = sum((r["target"] for r in rows), Z)
    actual = sum((r["actual"] for r in rows), Z)
    return {
        "qty": wo.qty,
        "qty_done": wo.qty_done,
        "scrap_qty": wo.scrap_qty,
        "rows": rows,
        "planned": planned,
        "target": target,
        "actual": actual,
        "variance": actual - target,
        "planned_unit_cost": st.unit(planned / wo.qty) if wo.qty else None,
        "actual_unit_cost": st.unit(actual / wo.qty_done) if wo.qty_done else None,
    }


# ------------------------------------------------------------------ work centres and capacity


def list_work_centres(ctx: Ctx) -> dict[str, Any]:
    mf.ensure_work_centres(ctx)
    wcs = list(ctx.session.execute(select(WorkCentre).order_by(WorkCentre.code)).scalars())
    month_start = ctx.today.replace(day=1)
    booked = defaultdict(lambda: [Z, Z])
    for wc_id, h, c in ctx.session.execute(
        select(
            WorkOrderOperation.work_centre_id,
            func.sum(OperationConfirmation.setup_hours + OperationConfirmation.run_hours),
            func.sum(OperationConfirmation.labour_cost + OperationConfirmation.overhead_cost),
        )
        .join(WorkOrderOperation, WorkOrderOperation.id == OperationConfirmation.operation_id)
        .where(OperationConfirmation.date >= month_start)
        .group_by(WorkOrderOperation.work_centre_id)
    ).all():
        booked[wc_id] = [Decimal(h or 0), Decimal(c or 0)]
    load: dict[uuid.UUID, Decimal] = defaultdict(lambda: Z)
    for wo in ctx.session.execute(select(WorkOrder).where(WorkOrder.status.in_(mf.OPEN), WorkOrder.routed)).scalars():
        for op in wo.operations:
            load[op.work_centre_id] += _remaining_hours(wo, op)
    routes = dict(
        ctx.session.execute(
            select(BomOperation.work_centre_id, func.count(func.distinct(Bom.id)))
            .join(Bom, Bom.id == BomOperation.bom_id)
            .where(Bom.is_active.is_(True))
            .group_by(BomOperation.work_centre_id)
        ).all()
    )
    rows = [
        {
            "code": w.code,
            "name": w.name,
            "cost_centre": w.cost_centre,
            "hours_per_day": w.hours_per_day,
            "days_per_week": w.days_per_week,
            "weekly_hours": w.weekly_hours,
            "labour_rate": w.labour_rate,
            "overhead_rate": w.overhead_rate,
            "rate": w.rate,
            "is_active": w.is_active,
            "notes": w.notes,
            "hours_this_month": booked[w.id][0],
            "absorbed_this_month": booked[w.id][1],
            "open_load_hours": load[w.id],
            "boms": routes.get(w.id, 0),
        }
        for w in wcs
    ]
    return {"as_of": ctx.today, "rows": rows}


def _week_start(d: date) -> date:
    return d - timedelta(days=d.weekday())


def capacity(ctx: Ctx, *, weeks: int = 6) -> dict[str, Any]:
    """Load against capacity per work centre and week.

    Each open operation's remaining standard hours land in the week its work order is due
    (or starts, with no due date). Anything due before this week counts in this week, as it
    is already late. Released and started orders are firm; drafts are shown apart.
    """
    mf.ensure_work_centres(ctx)
    first = _week_start(ctx.today)
    starts = [first + timedelta(weeks=i) for i in range(weeks)]
    wcs = list(
        ctx.session.execute(
            select(WorkCentre).where(WorkCentre.is_active.is_(True)).order_by(WorkCentre.code)
        ).scalars()
    )
    firm: dict[tuple[uuid.UUID, int], Decimal] = defaultdict(lambda: Z)
    draft: dict[tuple[uuid.UUID, int], Decimal] = defaultdict(lambda: Z)
    late: dict[uuid.UUID, Decimal] = defaultdict(lambda: Z)
    beyond: dict[uuid.UUID, Decimal] = defaultdict(lambda: Z)
    for wo in ctx.session.execute(select(WorkOrder).where(WorkOrder.status.in_(mf.OPEN), WorkOrder.routed)).scalars():
        when = wo.due_date or wo.date
        idx = 0 if when < first else (when - first).days // 7
        for op in wo.operations:
            h = _remaining_hours(wo, op)
            if not h:
                continue
            if idx >= weeks:
                beyond[op.work_centre_id] += h
                continue
            (draft if wo.status == "draft" else firm)[(op.work_centre_id, idx)] += h
            if when < ctx.today and wo.status != "draft":
                late[op.work_centre_id] += h
    rows = []
    for w in wcs:
        cap = w.weekly_hours
        cells = []
        for i, st_ in enumerate(starts):
            f, d = firm[(w.id, i)], draft[(w.id, i)]
            cells.append(
                {
                    "week": st_,
                    "capacity": cap,
                    "firm": f,
                    "draft": d,
                    "load_pct": round(f / cap * 100) if cap else None,
                }
            )
        rows.append(
            {
                "code": w.code,
                "name": w.name,
                "weekly_hours": cap,
                "weeks": cells,
                "late_hours": late[w.id],
                "later_hours": beyond[w.id],
                "overloaded": [c["week"] for c in cells if c["firm"] > cap],
            }
        )
    return {"as_of": ctx.today, "weeks": starts, "rows": rows}


def dispatch(ctx: Ctx, code: str) -> dict[str, Any]:
    """The queue at one work centre: open operations, earliest due first."""
    wc = mf.work_centre(ctx, code)
    rows = []
    q = (
        select(WorkOrderOperation, WorkOrder)
        .join(WorkOrder, WorkOrder.id == WorkOrderOperation.work_order_id)
        .where(
            WorkOrderOperation.work_centre_id == wc.id,
            WorkOrderOperation.status != "done",
            WorkOrder.status.in_(("released", "in_progress")),
        )
    )
    pairs = list(ctx.session.execute(q).all())
    items = _items(ctx, {wo.item_id for _, wo in pairs})
    for op, wo in pairs:
        before = [o for o in wo.operations if o.seq < op.seq]
        prev_good = before[-1].qty_good if before else wo.qty
        it = items[wo.item_id]
        rows.append(
            {
                "work_order_id": str(wo.id),
                "number": wo.number,
                "item": {"sku": it.sku, "name": it.name, "uom": it.uom},
                "seq": op.seq,
                "description": op.description,
                "status": op.status,
                "qty": wo.qty,
                "qty_good": op.qty_good,
                "qty_scrap": op.qty_scrap,
                "ready_qty": max(prev_good - op.qty_good - op.qty_scrap, Z),
                "remaining_hours": _remaining_hours(wo, op),
                "due_date": wo.due_date,
                "late": wo.due_date is not None and wo.due_date < ctx.today,
            }
        )
    rows.sort(key=lambda r: (r["due_date"] or date.max, r["number"], r["seq"]))
    return {"code": wc.code, "name": wc.name, "rows": rows}


# ------------------------------------------------------------------ plan


def plan(ctx: Ctx, *, horizon_days: int = 30) -> dict[str, Any]:
    """What to make and what to buy.

    Make: open sales orders for items with a BOM that stock and open work orders cannot cover
    (earliest delivery first, one suggestion per order), and made-to-stock items below their
    reorder level. Buy: components that open work orders and these suggestions still need,
    beyond what the stores hold.
    """
    until = ctx.today + timedelta(days=horizon_days)
    with_bom = {b.item_id: b for b in ctx.session.execute(select(Bom).where(Bom.is_default.is_(True))).scalars()}
    rows = ctx.session.execute(
        select(SalesOrderLine, SalesOrder)
        .join(SalesOrder, SalesOrder.id == SalesOrderLine.sales_order_id)
        .where(SalesOrder.status == "open", SalesOrderLine.qty > SalesOrderLine.delivered_qty)
        .order_by(func.coalesce(SalesOrder.delivery_date, SalesOrder.date), SalesOrder.number)
    ).all()
    demand: dict[uuid.UUID, list[tuple[SalesOrderLine, SalesOrder]]] = defaultdict(list)
    for ln, so in rows:
        if ln.item_id in with_bom and (so.delivery_date or so.date) <= until:
            demand[ln.item_id].append((ln, so))
    # Work orders already raised for an order cover that order first.
    linked = dict(
        ctx.session.execute(
            select(WorkOrder.sales_order_id, func.sum(WorkOrder.qty - WorkOrder.qty_done))
            .where(WorkOrder.status.in_(mf.OPEN), WorkOrder.sales_order_id.is_not(None))
            .group_by(WorkOrder.sales_order_id)
        ).all()
    )
    items = _items(ctx, set(with_bom) | set(demand))
    customers = dict(ctx.session.execute(select(Customer.id, Customer.name)).all())
    make: list[dict[str, Any]] = []
    for item_id, b in with_bom.items():
        it = items.get(item_id)
        if it is None or not it.is_active:
            continue
        stock, _ = mf.on_hand(ctx, item_id)
        unlinked_wo = mf.open_wo_qty(ctx, item_id) - sum(
            (Decimal(linked.get(so.id, 0)) for _, so in demand.get(item_id, [])), Z
        )
        free = stock + max(unlinked_wo, Z)
        for ln, so in demand.get(item_id, []):
            need = ln.qty - ln.delivered_qty - Decimal(linked.get(so.id, 0))
            if need <= 0:
                continue
            take = min(free, need)
            free -= take
            short = need - take
            if short > 0:
                make.append(
                    {
                        "kind": "order",
                        "item_id": str(item_id),
                        "sku": it.sku,
                        "name": it.name,
                        "uom": it.uom,
                        "qty": short,
                        "bom": b.code,
                        "sales_order_id": str(so.id),
                        "sales_order": so.number,
                        "customer": customers.get(so.customer_id),
                        "due_date": so.delivery_date,
                        "ordered": ln.qty - ln.delivered_qty,
                        "covered": take,
                    }
                )
        if it.reorder_level is not None and stock + mf.open_wo_qty(ctx, item_id) < it.reorder_level:
            planned = sum((Decimal(m["qty"]) for m in make if m["sku"] == it.sku), Z)
            if stock + mf.open_wo_qty(ctx, item_id) + planned < it.reorder_level:
                make.append(
                    {
                        "kind": "stock",
                        "item_id": str(item_id),
                        "sku": it.sku,
                        "name": it.name,
                        "uom": it.uom,
                        "qty": it.reorder_qty or (it.reorder_level - stock),
                        "bom": b.code,
                        "sales_order_id": None,
                        "sales_order": None,
                        "customer": None,
                        "due_date": None,
                        "on_hand": stock,
                        "reorder_level": it.reorder_level,
                    }
                )
    # Components: open work orders first, then what the suggestions would need.
    need: dict[uuid.UUID, dict[str, Decimal]] = defaultdict(lambda: {"open": Z, "planned": Z})
    for wo in ctx.session.execute(select(WorkOrder).where(WorkOrder.status.in_(mf.OPEN))).scalars():
        for m in wo.materials:
            left = m.required_qty - m.issued_qty
            if left > 0:
                need[m.item_id]["open"] += left
    for s in make:
        b = with_bom[uuid.UUID(s["item_id"])]
        for comp_id, q in mf.needs(b, Decimal(s["qty"])):
            need[comp_id]["planned"] += q
    comps = _items(ctx, set(need))
    buy = []
    for comp_id, n in need.items():
        it = comps[comp_id]
        have, _ = mf.on_hand(ctx, comp_id)
        total = n["open"] + n["planned"]
        if have < total:
            buy.append(
                {
                    "sku": it.sku,
                    "name": it.name,
                    "uom": it.uom,
                    "needed_open": n["open"],
                    "needed_planned": n["planned"],
                    "on_hand": have,
                    "short": total - have,
                    "short_now": max(n["open"] - have, Z),
                    "lead_time_days": it.lead_time_days,
                    "made_here": comp_id in with_bom,
                }
            )
    buy.sort(key=lambda r: (-r["short_now"], -r["short"]))
    return {"as_of": ctx.today, "horizon_days": horizon_days, "make": make, "buy": buy}


# ------------------------------------------------------------------ overview and checks


def wip_check(ctx: Ctx) -> dict[str, Any]:
    """The work-in-progress account against the material cost of open work orders."""
    acct = ctx.config.coa.mapping.get("wip")
    ledger = gl.balances(ctx, codes=[acct]).get(acct, Z) if acct else Z
    orders = Z
    for wo in ctx.session.execute(select(WorkOrder).where(WorkOrder.status != "cancelled")).scalars():
        orders += wo.wip
    return {"account": acct, "ledger": ledger, "work_orders": orders, "difference": ledger - orders}


def overview(ctx: Ctx) -> dict[str, Any]:
    month_start = ctx.today.replace(day=1)
    counts = dict(ctx.session.execute(select(WorkOrder.status, func.count()).group_by(WorkOrder.status)).all())
    late = ctx.session.execute(
        select(func.count()).where(
            WorkOrder.status.in_(mf.OPEN), WorkOrder.due_date.is_not(None), WorkOrder.due_date < ctx.today
        )
    ).scalar_one()
    finished = ctx.session.execute(
        select(func.coalesce(func.sum(ProductionLog.value), 0), func.count()).where(
            ProductionLog.kind == "finish", ProductionLog.date >= month_start
        )
    ).one()
    variance = ctx.session.execute(
        select(func.coalesce(func.sum(ProductionLog.value), 0)).where(
            ProductionLog.kind == "close", ProductionLog.date >= month_start
        )
    ).scalar_one()
    p = plan(ctx)
    return {
        "as_of": ctx.today,
        "enabled": mf.enabled(ctx),
        "work_orders": {k: counts.get(k, 0) for k in ("draft", "released", "in_progress", "completed", "closed")},
        "late": late,
        "finished_this_month": {"value": Decimal(finished[0]), "receipts": finished[1]},
        "variance_this_month": Decimal(variance),
        "wip": wip_check(ctx),
        "to_make": len(p["make"]),
        "to_buy": len(p["buy"]),
        "boms": ctx.session.execute(select(func.count()).select_from(Bom).where(Bom.is_active.is_(True))).scalar_one(),
    }
