"""Read models for inventory: stock on hand, the stock ledger, batches, entries and checks."""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select

from ...kernel.context import Ctx
from ...kernel.errors import NotFound
from ..ledger import service as gl
from ..ledger.models import JournalEntry
from ..o2c.models import Delivery, DeliveryLine, Item, SalesInvoice, SalesInvoiceLine
from .models import Batch, StockBin, StockEntry, StockEntryLine, StockLot, StockMove, Warehouse
from .service import unit

Z = Decimal("0")


def _wh_map(ctx: Ctx) -> dict[uuid.UUID, Warehouse]:
    return {w.id: w for w in ctx.session.execute(select(Warehouse)).scalars()}


def warehouses(ctx: Ctx) -> list[dict[str, Any]]:
    held = {
        wid: (n, v)
        for wid, n, v in ctx.session.execute(
            select(StockBin.warehouse_id, func.count().filter(StockBin.qty > 0), func.sum(StockBin.value)).group_by(
                StockBin.warehouse_id
            )
        ).all()
    }
    out = []
    for w in ctx.session.execute(select(Warehouse).order_by(Warehouse.code)).scalars():
        n, v = held.get(w.id, (0, Z))
        out.append(
            {
                "id": str(w.id),
                "code": w.code,
                "name": w.name,
                "address": w.address,
                "is_active": w.is_active,
                "is_default": ctx.config.inventory.default_warehouse == w.code,
                "items": n,
                "value": v or Z,
            }
        )
    return out


def shipped(ctx: Ctx, *, days: int, warehouse_id: uuid.UUID | None = None) -> dict[uuid.UUID, Decimal]:
    """Quantity sold out of stock per item over the last ``days`` (deliveries and direct invoices)."""
    since = ctx.today - timedelta(days=days)
    q = select(StockMove.item_id, func.sum(-StockMove.qty)).where(
        StockMove.source_type.in_(("delivery", "invoice")),
        StockMove.reverses_id.is_(None),
        StockMove.qty < 0,
        StockMove.date > since,
        StockMove.date <= ctx.today,
    )
    if warehouse_id is not None:
        q = q.where(StockMove.warehouse_id == warehouse_id)
    return {k: v for k, v in ctx.session.execute(q.group_by(StockMove.item_id)).all()}


def _status(qty: Decimal, level: Decimal | None) -> str:
    if qty <= 0:
        return "out"
    if level is not None and qty <= level:
        return "low"
    return "ok"


def stock_summary(
    ctx: Ctx,
    *,
    as_of: date | None = None,
    warehouse: str | None = None,
    q: str | None = None,
    status: str | None = None,
    usage_days: int = 30,
) -> dict[str, Any]:
    """Quantity and value per item, per warehouse, now or as of a date (from the stock ledger)."""
    whs = _wh_map(ctx)
    wh_id = next((w.id for w in whs.values() if w.code == warehouse), None) if warehouse else None
    if warehouse and wh_id is None:
        raise NotFound(f"no warehouse {warehouse}")
    if as_of is None:
        rows = ctx.session.execute(select(StockBin.item_id, StockBin.warehouse_id, StockBin.qty, StockBin.value)).all()
    else:
        rows = ctx.session.execute(
            select(StockMove.item_id, StockMove.warehouse_id, func.sum(StockMove.qty), func.sum(StockMove.value))
            .where(StockMove.date <= as_of)
            .group_by(StockMove.item_id, StockMove.warehouse_id)
        ).all()
    by_item: dict[uuid.UUID, list[tuple[uuid.UUID, Decimal, Decimal]]] = defaultdict(list)
    for item_id, wid, qty, val in rows:
        if wh_id is None or wid == wh_id:
            by_item[item_id].append((wid, qty or Z, val or Z))
    used = shipped(ctx, days=usage_days, warehouse_id=wh_id)
    items = ctx.session.execute(
        select(Item).where(Item.is_stock_item.is_(True), Item.is_active.is_(True)).order_by(Item.sku)
    ).scalars()
    out, tq, tv = [], Z, Z
    for it in items:
        if q and q.lower() not in f"{it.sku} {it.name}".lower():
            continue
        parts = by_item.get(it.id, [])
        qty = sum((p[1] for p in parts), Z)
        val = sum((p[2] for p in parts), Z)
        daily = (used.get(it.id, Z) / usage_days) if usage_days else Z
        st = _status(qty, it.reorder_level)
        if status and st != status:
            continue
        out.append(
            {
                "item_id": str(it.id),
                "sku": it.sku,
                "name": it.name,
                "uom": it.uom,
                "qty": qty,
                "value": val,
                "avg_cost": unit(val / qty) if qty > 0 else None,
                "sale_rate": it.rate,
                "reorder_level": it.reorder_level,
                "reorder_qty": it.reorder_qty,
                "has_batch": it.has_batch,
                "status": st,
                "daily_usage": unit(daily),
                "days_of_cover": int(qty / daily) if daily > 0 else None,
                "warehouses": [
                    {"code": whs[w].code, "qty": wq, "value": wv}
                    for w, wq, wv in sorted(parts, key=lambda p: whs[p[0]].code)
                ],
            }
        )
        tq += qty
        tv += val
    return {
        "as_of": as_of or ctx.today,
        "warehouse": warehouse,
        "valuation": ctx.config.inventory.valuation,
        "items": out,
        "total_value": tv,
        "counts": {
            "out": sum(1 for r in out if r["status"] == "out"),
            "low": sum(1 for r in out if r["status"] == "low"),
            "ok": sum(1 for r in out if r["status"] == "ok"),
        },
    }


def _item(ctx: Ctx, ref: str) -> Item:
    try:
        it = ctx.session.get(Item, uuid.UUID(ref))
    except ValueError:
        it = ctx.session.execute(select(Item).where(Item.sku == ref)).scalar_one_or_none()
    if it is None:
        raise NotFound("item not found")
    return it


def _source_labels(ctx: Ctx, moves: list[StockMove]) -> dict[uuid.UUID, dict[str, Any]]:
    ids: dict[str, set[uuid.UUID]] = defaultdict(set)
    for m in moves:
        ids[m.source_type].add(m.source_id)
    out: dict[uuid.UUID, dict[str, Any]] = {}
    if ids.get("stock_entry"):
        for se in ctx.session.execute(select(StockEntry).where(StockEntry.id.in_(ids["stock_entry"]))).scalars():
            kind = "opening" if se.purpose == "opening" else se.kind
            out[se.id] = {"type": "stock_entry", "kind": kind, "number": se.number, "id": str(se.id)}
    if ids.get("delivery"):
        for dn in ctx.session.execute(select(Delivery).where(Delivery.id.in_(ids["delivery"]))).scalars():
            out[dn.id] = {"type": "delivery", "kind": "delivery", "number": dn.number, "id": str(dn.id)}
    if ids.get("invoice"):
        for inv in ctx.session.execute(select(SalesInvoice).where(SalesInvoice.id.in_(ids["invoice"]))).scalars():
            out[inv.id] = {"type": "invoice", "kind": "invoice", "number": inv.number, "id": str(inv.id)}
    return out


def stock_ledger(
    ctx: Ctx, ref: str, *, warehouse: str | None = None, start: date | None = None, end: date | None = None
) -> dict[str, Any]:
    """Every movement of one item, with the running quantity and value."""
    it = _item(ctx, ref)
    whs = _wh_map(ctx)
    wh_id = next((w.id for w in whs.values() if w.code == warehouse), None) if warehouse else None
    base = select(StockMove).where(StockMove.item_id == it.id)
    if wh_id:
        base = base.where(StockMove.warehouse_id == wh_id)
    open_q, open_v = Z, Z
    if start:
        oq, ov = ctx.session.execute(
            select(func.sum(StockMove.qty), func.sum(StockMove.value)).where(
                StockMove.item_id == it.id,
                StockMove.date < start,
                *([StockMove.warehouse_id == wh_id] if wh_id else []),
            )
        ).one()
        open_q, open_v = oq or Z, ov or Z
        base = base.where(StockMove.date >= start)
    if end:
        base = base.where(StockMove.date <= end)
    moves = list(ctx.session.execute(base.order_by(StockMove.seq)).scalars())
    labels = _source_labels(ctx, moves)
    batches = {b.id: b.number for b in ctx.session.execute(select(Batch).where(Batch.item_id == it.id)).scalars()}
    rq, rv = open_q, open_v
    lines = []
    for m in moves:
        rq += m.qty
        rv += m.value
        lines.append(
            {
                "id": str(m.id),
                "date": m.date,
                "warehouse": whs[m.warehouse_id].code,
                "batch": batches.get(m.batch_id) if m.batch_id else None,
                "qty": m.qty,
                "rate": m.rate,
                "value": m.value,
                "balance_qty": rq,
                "balance_value": rv,
                "source": labels.get(m.source_id, {"type": m.source_type, "id": str(m.source_id)}),
                "reversal": m.reverses_id is not None,
            }
        )
    bins = [
        {
            "warehouse": whs[b.warehouse_id].code,
            "qty": b.qty,
            "value": b.value,
            "avg_cost": unit(b.value / b.qty) if b.qty > 0 else None,
        }
        for b in ctx.session.execute(select(StockBin).where(StockBin.item_id == it.id)).scalars()
    ]
    return {
        "item": {
            "id": str(it.id),
            "sku": it.sku,
            "name": it.name,
            "uom": it.uom,
            "is_stock_item": it.is_stock_item,
            "has_batch": it.has_batch,
            "shelf_life_days": it.shelf_life_days,
            "reorder_level": it.reorder_level,
            "reorder_qty": it.reorder_qty,
            "lead_time_days": it.lead_time_days,
            "sale_rate": it.rate,
        },
        "warehouse": warehouse,
        "opening": {"qty": open_q, "value": open_v},
        "lines": lines,
        "closing": {"qty": rq, "value": rv},
        "bins": sorted(bins, key=lambda b: b["warehouse"]),
        "batches": batch_list(ctx, item_id=it.id, include_empty=False)["batches"],
    }


def batch_list(
    ctx: Ctx, *, within_days: int | None = None, item_id: uuid.UUID | None = None, include_empty: bool = False
) -> dict[str, Any]:
    """Batches with stock per warehouse and days to expiry, soonest first."""
    whs = _wh_map(ctx)
    q = (
        select(Batch, Item, StockLot.warehouse_id, func.coalesce(func.sum(StockLot.qty_left), 0))
        .join(Item, Item.id == Batch.item_id)
        .outerjoin(StockLot, StockLot.batch_id == Batch.id)
        .group_by(Batch.id, Item.id, StockLot.warehouse_id)
        .order_by(Batch.expiry_date.asc().nulls_last(), Item.sku, Batch.number)
    )
    if item_id:
        q = q.where(Batch.item_id == item_id)
    if within_days is not None:
        q = q.where(Batch.expiry_date <= ctx.today + timedelta(days=within_days))
    out = []
    for bt, it, wid, qty in ctx.session.execute(q).all():
        qty = Decimal(qty)
        if qty <= 0 and not include_empty:
            continue
        days = (bt.expiry_date - ctx.today).days if bt.expiry_date else None
        state = "ok" if days is None else ("expired" if days < 0 else ("expiring" if days <= 45 else "ok"))
        out.append(
            {
                "batch_id": str(bt.id),
                "batch": bt.number,
                "item_id": str(it.id),
                "sku": it.sku,
                "name": it.name,
                "uom": it.uom,
                "warehouse": whs[wid].code if wid else None,
                "qty": qty,
                "mfg_date": bt.mfg_date,
                "expiry_date": bt.expiry_date,
                "days_left": days,
                "state": state,
            }
        )
    return {"as_of": ctx.today, "batches": out}


def list_entries(
    ctx: Ctx, *, kind: str | None = None, status: str | None = None, limit: int = 100, offset: int = 0
) -> list[dict[str, Any]]:
    whs = _wh_map(ctx)
    q = select(StockEntry).order_by(StockEntry.date.desc(), StockEntry.created_at.desc()).limit(limit).offset(offset)
    if kind:
        q = q.where(StockEntry.kind == kind)
    if status:
        q = q.where(StockEntry.status == status)
    return [
        {
            "id": str(se.id),
            "number": se.number,
            "kind": se.kind,
            "purpose": se.purpose,
            "date": se.date,
            "status": se.status,
            "from_warehouse": whs[se.from_warehouse_id].code if se.from_warehouse_id else None,
            "to_warehouse": whs[se.to_warehouse_id].code if se.to_warehouse_id else None,
            "supplier": se.supplier,
            "reference": se.reference,
            "reason": se.reason,
            "lines": len(se.lines),
            "value": se.value,
            "created_by": se.created_by,
        }
        for se in ctx.session.execute(q).scalars()
    ]


def get_entry(ctx: Ctx, entry_id: uuid.UUID) -> dict[str, Any]:
    se = ctx.session.get(StockEntry, entry_id)
    if se is None:
        raise NotFound("stock entry not found")
    whs = _wh_map(ctx)
    items = {
        i.id: i for i in ctx.session.execute(select(Item).where(Item.id.in_([ln.item_id for ln in se.lines]))).scalars()
    }
    journals = [
        {
            "id": str(je.id),
            "number": je.number,
            "date": je.date,
            "reverses": str(je.reverses_id) if je.reverses_id else None,
        }
        for je in ctx.session.execute(
            select(JournalEntry)
            .where(JournalEntry.source_type == "stock_entry", JournalEntry.source_id == str(se.id))
            .order_by(JournalEntry.created_at)
        ).scalars()
    ]
    lines = []
    for ln in se.lines:
        it = items[ln.item_id]
        lines.append(
            {
                "line_no": ln.line_no,
                "item_id": str(it.id),
                "sku": it.sku,
                "name": it.name,
                "uom": it.uom,
                "qty": ln.qty,
                "counted_qty": ln.counted_qty,
                "rate": ln.rate,
                "batch_no": ln.batch_no,
                "mfg_date": ln.mfg_date,
                "expiry_date": ln.expiry_date,
                "value": ln.value,
            }
        )
    return {
        "id": str(se.id),
        "number": se.number,
        "kind": se.kind,
        "purpose": se.purpose,
        "date": se.date,
        "status": se.status,
        "from_warehouse": whs[se.from_warehouse_id].code if se.from_warehouse_id else None,
        "to_warehouse": whs[se.to_warehouse_id].code if se.to_warehouse_id else None,
        "supplier": se.supplier,
        "reference": se.reference,
        "reason": se.reason,
        "value": se.value,
        "created_by": se.created_by,
        "created_at": se.created_at,
        "lines": lines,
        "journals": journals,
    }


def valuation_check(ctx: Ctx) -> dict[str, Any]:
    """The inventory account against the stock ledger. They should always agree."""
    acct = ctx.config.coa.mapping.get("inventory")
    ledger = gl.balances(ctx, codes=[acct]).get(acct, Z) if acct else Z
    stock = ctx.session.execute(select(func.coalesce(func.sum(StockBin.value), 0))).scalar_one()
    stock = Decimal(stock)
    return {"account": acct, "ledger": ledger, "stock": stock, "difference": ledger - stock}


def sold_below_cost(ctx: Ctx, *, days: int = 30) -> list[dict[str, Any]]:
    """Delivered lines whose invoiced price came in under what the goods cost."""
    since = ctx.today - timedelta(days=days)
    rows = ctx.session.execute(
        select(
            Delivery.number,
            Delivery.date,
            Item.sku,
            DeliveryLine.qty,
            DeliveryLine.cost,
            SalesInvoiceLine.taxable,
            SalesInvoiceLine.qty,
        )
        .join(DeliveryLine, DeliveryLine.delivery_id == Delivery.id)
        .join(Item, Item.id == DeliveryLine.item_id)
        .join(SalesInvoiceLine, SalesInvoiceLine.so_line_id == DeliveryLine.so_line_id)
        .join(SalesInvoice, SalesInvoice.id == SalesInvoiceLine.invoice_id)
        .where(
            Delivery.status == "submitted",
            Delivery.date > since,
            DeliveryLine.cost.is_not(None),
            SalesInvoice.status != "cancelled",
        )
    ).all()
    out = []
    for number, on, sku, dq, cost, taxable, iq in rows:
        if not dq or not iq:
            continue
        unit_cost, unit_price = cost / dq, taxable / iq
        if unit_price < unit_cost:
            out.append(
                {
                    "delivery": number,
                    "date": on,
                    "sku": sku,
                    "unit_cost": unit(unit_cost),
                    "unit_price": unit(unit_price),
                }
            )
    return out


def item_stock_map(ctx: Ctx) -> dict[uuid.UUID, Decimal]:
    """On-hand quantity per item, all warehouses (used by sales screens)."""
    return {
        k: v
        for k, v in ctx.session.execute(
            select(StockBin.item_id, func.sum(StockBin.qty)).group_by(StockBin.item_id)
        ).all()
    }


__all__ = [
    "batch_list",
    "get_entry",
    "item_stock_map",
    "list_entries",
    "shipped",
    "sold_below_cost",
    "stock_ledger",
    "stock_summary",
    "valuation_check",
    "warehouses",
]

_ = StockEntryLine  # imported for type completeness of the module's tables
