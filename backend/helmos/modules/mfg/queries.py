"""Manufacturing reads: BOMs with their cost, work orders, the production plan and the WIP check."""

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
from .models import Bom, ProductionLog, WorkOrder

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
    }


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
    conv_planned = st.money(b.conversion_cost * wo.qty / b.output_qty) if b else Z
    material_planned = Z
    mats = []
    for m in wo.materials:
        it = items[m.item_id]
        uc, _ = mf.unit_cost(ctx, it)
        material_planned += st.money((uc or Z) * m.required_qty)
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
            "conversion_absorbed": wo.conversion_absorbed,
            "wip": wo.wip,
            "variance": wo.variance,
            "unit_cost": (
                st.unit((wo.material_absorbed + wo.conversion_absorbed) / wo.qty_done) if wo.qty_done else None
            ),
        },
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
