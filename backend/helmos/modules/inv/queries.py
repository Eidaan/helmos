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
from .models import (
    Batch,
    InspectionLot,
    StockBin,
    StockCount,
    StockEntry,
    StockEntryLine,
    StockLot,
    StockMove,
    Warehouse,
)
from .service import REASON_LABEL, money, unit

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


def held_map(ctx: Ctx) -> dict[tuple[uuid.UUID, uuid.UUID], dict[str, Decimal]]:
    """Stock that is not free to use, per (item, warehouse) and stock type: in quality
    inspection or blocked after a rejection."""
    out: dict[tuple[uuid.UUID, uuid.UUID], dict[str, Decimal]] = defaultdict(dict)
    for item_id, wid, stype, qty in ctx.session.execute(
        select(StockLot.item_id, StockLot.warehouse_id, StockLot.stock_type, func.sum(StockLot.qty_left))
        .where(StockLot.qty_left > 0, StockLot.stock_type != "unrestricted")
        .group_by(StockLot.item_id, StockLot.warehouse_id, StockLot.stock_type)
    ).all():
        out[(item_id, wid)][stype] = qty
    return out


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
    held = held_map(ctx) if as_of is None else {}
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
        quality = sum((held.get((it.id, p[0]), {}).get("quality", Z) for p in parts), Z)
        blocked = sum((held.get((it.id, p[0]), {}).get("blocked", Z) for p in parts), Z)
        free = qty - quality - blocked
        daily = (used.get(it.id, Z) / usage_days) if usage_days else Z
        st = _status(free, it.reorder_level)
        if status and st != status:
            continue
        out.append(
            {
                "item_id": str(it.id),
                "sku": it.sku,
                "name": it.name,
                "uom": it.uom,
                "qty": qty,
                "free_qty": free,
                "quality_qty": quality,
                "blocked_qty": blocked,
                "value": val,
                "avg_cost": unit(val / qty) if qty > 0 else None,
                "sale_rate": it.rate,
                "inspect_on_receipt": it.inspect_on_receipt,
                "reorder_level": it.reorder_level,
                "reorder_qty": it.reorder_qty,
                "has_batch": it.has_batch,
                "status": st,
                "daily_usage": unit(daily),
                "days_of_cover": int(free / daily) if daily > 0 and free > 0 else None,
                "warehouses": [
                    {
                        "code": whs[w].code,
                        "qty": wq,
                        "value": wv,
                        "quality_qty": held.get((it.id, w), {}).get("quality", Z),
                        "blocked_qty": held.get((it.id, w), {}).get("blocked", Z),
                    }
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
        "held": {
            "quality": sum((r["quality_qty"] for r in out), Z),
            "blocked": sum((r["blocked_qty"] for r in out), Z),
            "items": sum(1 for r in out if r["quality_qty"] or r["blocked_qty"]),
        },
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
    if ids.get("inspection_lot"):
        for lot in ctx.session.execute(
            select(InspectionLot).where(InspectionLot.id.in_(ids["inspection_lot"]))
        ).scalars():
            out[lot.id] = {"type": "inspection_lot", "kind": "scrap", "number": lot.number, "id": str(lot.id)}
    if ids.get("purchase_return"):
        from ..p2p.models import PurchaseReturn

        for ret in ctx.session.execute(
            select(PurchaseReturn).where(PurchaseReturn.id.in_(ids["purchase_return"]))
        ).scalars():
            out[ret.id] = {"type": "purchase_return", "kind": "return", "number": ret.number, "id": str(ret.id)}
    if ids.get("landed_cost"):
        from ..p2p.models import PurchaseBill

        for bill in ctx.session.execute(select(PurchaseBill).where(PurchaseBill.id.in_(ids["landed_cost"]))).scalars():
            out[bill.id] = {
                "type": "purchase_bill",
                "kind": "landed_cost",
                "number": bill.supplier_invoice_no,
                "id": str(bill.id),
            }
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
                "stock_type": m.stock_type,
            }
        )
    held = held_map(ctx)
    bins = [
        {
            "warehouse": whs[b.warehouse_id].code,
            "qty": b.qty,
            "value": b.value,
            "avg_cost": unit(b.value / b.qty) if b.qty > 0 else None,
            "quality_qty": held.get((it.id, b.warehouse_id), {}).get("quality", Z),
            "blocked_qty": held.get((it.id, b.warehouse_id), {}).get("blocked", Z),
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
            "inspect_on_receipt": it.inspect_on_receipt,
        },
        "warehouse": warehouse,
        "opening": {"qty": open_q, "value": open_v},
        "lines": lines,
        "closing": {"qty": rq, "value": rv},
        "bins": sorted(bins, key=lambda b: b["warehouse"]),
        "batches": batch_list(ctx, item_id=it.id, include_empty=False)["batches"],
        "inspections": inspection_lots(ctx, item_id=it.id, limit=20),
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
            "reason_code": se.reason_code,
            "reason_label": REASON_LABEL.get(se.reason_code or "", None),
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
        "reason_code": se.reason_code,
        "reason_label": REASON_LABEL.get(se.reason_code or "", None),
        "value": se.value,
        "created_by": se.created_by,
        "created_at": se.created_at,
        "lines": lines,
        "journals": journals,
        "inspections": [
            {"id": str(lot.id), "number": lot.number, "status": lot.status, "item_id": str(lot.item_id)}
            for lot in ctx.session.execute(
                select(InspectionLot).where(InspectionLot.stock_entry_id == se.id).order_by(InspectionLot.number)
            ).scalars()
        ],
        "count": next(
            (
                {"id": str(c.id), "number": c.number}
                for c in ctx.session.execute(select(StockCount).where(StockCount.stock_entry_id == se.id)).scalars()
            ),
            None,
        ),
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
    """Free quantity on hand per item, all warehouses (used by sales screens): stock waiting
    on inspection or blocked cannot be sold."""
    out = {
        k: v
        for k, v in ctx.session.execute(
            select(StockBin.item_id, func.sum(StockBin.qty)).group_by(StockBin.item_id)
        ).all()
    }
    for (item_id, _), per in held_map(ctx).items():
        if item_id in out:
            out[item_id] -= sum(per.values(), Z)
    return out


def _journals(ctx: Ctx, source_type: str, source_id: uuid.UUID) -> list[dict[str, Any]]:
    return [
        {"id": str(je.id), "number": je.number, "date": je.date, "memo": je.memo}
        for je in ctx.session.execute(
            select(JournalEntry)
            .where(JournalEntry.source_type == source_type, JournalEntry.source_id == str(source_id))
            .order_by(JournalEntry.created_at)
        ).scalars()
    ]


def journal_sources(ctx: Ctx, kind: str, doc_id: uuid.UUID) -> list[str]:
    """The source ids whose journals belong to an inventory document."""
    if kind == "count":
        sc = ctx.session.get(StockCount, doc_id)
        if sc is None:
            raise NotFound("stock count not found")
        return [str(sc.stock_entry_id)] if sc.stock_entry_id else []
    if kind == "inspection":
        lot = ctx.session.get(InspectionLot, doc_id)
        if lot is None:
            raise NotFound("inspection lot not found")
    return [str(doc_id)]


def _lot_row(lot: InspectionLot, it: Item, wh: Warehouse, batch: str | None, today: date) -> dict[str, Any]:
    left = lot.rejected_qty - lot.scrapped_qty - lot.returned_qty
    return {
        "id": str(lot.id),
        "number": lot.number,
        "date": lot.date,
        "status": lot.status,
        "item_id": str(it.id),
        "sku": it.sku,
        "name": it.name,
        "uom": it.uom,
        "warehouse": wh.code,
        "batch": batch,
        "supplier": lot.supplier,
        "reference": lot.reference,
        "receipt_id": str(lot.receipt_id) if lot.receipt_id else None,
        "qty": lot.qty,
        "rate": lot.rate,
        "value": money(lot.qty * lot.rate),
        "accepted_qty": lot.accepted_qty,
        "rejected_qty": lot.rejected_qty,
        "scrapped_qty": lot.scrapped_qty,
        "returned_qty": lot.returned_qty,
        "rejected_left": left,
        "defect": lot.defect,
        "age_days": (today - lot.date).days if lot.status == "open" else None,
        "decided_by": lot.decided_by,
        "decided_at": lot.decided_at,
    }


def inspection_lots(
    ctx: Ctx, *, status: str | None = None, item_id: uuid.UUID | None = None, limit: int = 200
) -> list[dict[str, Any]]:
    """Inspection lots, open ones first, newest first."""
    whs = _wh_map(ctx)
    q = (
        select(InspectionLot, Item, Batch.number)
        .join(Item, Item.id == InspectionLot.item_id)
        .outerjoin(Batch, Batch.id == InspectionLot.batch_id)
        .order_by((InspectionLot.status == "open").desc(), InspectionLot.date.desc(), InspectionLot.number.desc())
        .limit(limit)
    )
    if status == "rejected":
        q = q.where(
            InspectionLot.status == "decided",
            InspectionLot.rejected_qty > InspectionLot.scrapped_qty + InspectionLot.returned_qty,
        )
    elif status:
        q = q.where(InspectionLot.status == status)
    if item_id:
        q = q.where(InspectionLot.item_id == item_id)
    return [_lot_row(lot, it, whs[lot.warehouse_id], bn, ctx.today) for lot, it, bn in ctx.session.execute(q).all()]


def inspection_summary(ctx: Ctx) -> dict[str, Any]:
    """Counts for the stock screen's header."""
    rows = ctx.session.execute(
        select(InspectionLot.status, func.count(), func.sum(InspectionLot.qty * InspectionLot.rate)).group_by(
            InspectionLot.status
        )
    ).all()
    by = {st: (n, v or Z) for st, n, v in rows}
    blocked = ctx.session.execute(
        select(func.count()).where(
            InspectionLot.status == "decided",
            InspectionLot.rejected_qty > InspectionLot.scrapped_qty + InspectionLot.returned_qty,
        )
    ).scalar_one()
    return {
        "open": by.get("open", (0, Z))[0],
        "open_value": money(by.get("open", (0, Z))[1]),
        "decided": by.get("decided", (0, Z))[0],
        "with_rejected_stock": blocked,
    }


def inspection_lot(ctx: Ctx, lot_id: uuid.UUID) -> dict[str, Any]:
    lot = ctx.session.get(InspectionLot, lot_id)
    if lot is None:
        raise NotFound("inspection lot not found")
    it = ctx.session.get(Item, lot.item_id)
    wh = ctx.session.get(Warehouse, lot.warehouse_id)
    assert it is not None and wh is not None
    bt = ctx.session.get(Batch, lot.batch_id) if lot.batch_id else None
    se = ctx.session.get(StockEntry, lot.stock_entry_id)
    out = _lot_row(lot, it, wh, bt.number if bt else None, ctx.today)
    receipt = None
    returns: list[dict[str, Any]] = []
    if lot.receipt_id:
        from ..p2p.models import GoodsReceipt, PurchaseOrder, PurchaseReturn, PurchaseReturnLine, Supplier

        grn = ctx.session.get(GoodsReceipt, lot.receipt_id)
        if grn is not None:
            po = ctx.session.get(PurchaseOrder, grn.po_id)
            sup = ctx.session.get(Supplier, grn.supplier_id)
            receipt = {
                "id": str(grn.id),
                "number": grn.number,
                "date": grn.date,
                "order_id": str(grn.po_id),
                "order": po.number if po else None,
                "supplier_id": str(grn.supplier_id),
                "supplier": sup.name if sup else lot.supplier,
            }
            returns = [
                {"id": str(r.id), "number": r.number, "date": r.date, "qty": rl.qty, "value": rl.cost}
                for r, rl in ctx.session.execute(
                    select(PurchaseReturn, PurchaseReturnLine)
                    .join(PurchaseReturnLine, PurchaseReturnLine.return_id == PurchaseReturn.id)
                    .where(PurchaseReturn.receipt_id == grn.id, PurchaseReturnLine.item_id == lot.item_id)
                    .order_by(PurchaseReturn.date)
                ).all()
            ]
    out.update(
        {
            "checks": lot.checks,
            "notes": lot.notes,
            "inspect_on_receipt": it.inspect_on_receipt,
            "stock_entry": {"id": str(se.id), "number": se.number} if se else None,
            "receipt": receipt,
            "returns": returns,
            "scraps": lot.scrap_entries,
            "journals": _journals(ctx, "inspection_lot", lot.id),
        }
    )
    return out


def stock_counts(ctx: Ctx, *, status: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
    whs = _wh_map(ctx)
    q = select(StockCount).order_by(StockCount.date.desc(), StockCount.number.desc()).limit(limit)
    if status:
        q = q.where(StockCount.status == status)
    out = []
    for sc in ctx.session.execute(q).scalars():
        counted = sum(1 for ln in sc.lines if ln.counted_qty is not None)
        diffs = sum(1 for ln in sc.lines if ln.counted_qty is not None and ln.counted_qty != ln.book_qty)
        out.append(
            {
                "id": str(sc.id),
                "number": sc.number,
                "date": sc.date,
                "warehouse": whs[sc.warehouse_id].code,
                "status": sc.status,
                "lines": len(sc.lines),
                "counted": counted,
                "differences": diffs,
                "gain_value": sc.gain_value,
                "loss_value": sc.loss_value,
                "created_by": sc.created_by,
                "notes": sc.notes,
            }
        )
    return out


def stock_count(ctx: Ctx, count_id: uuid.UUID) -> dict[str, Any]:
    sc = ctx.session.get(StockCount, count_id)
    if sc is None:
        raise NotFound("stock count not found")
    whs = _wh_map(ctx)
    item_ids = [ln.item_id for ln in sc.lines]
    items = {i.id: i for i in ctx.session.execute(select(Item).where(Item.id.in_(item_ids))).scalars()}
    bids = [ln.batch_id for ln in sc.lines if ln.batch_id]
    batches = (
        {b.id: b.number for b in ctx.session.execute(select(Batch).where(Batch.id.in_(bids))).scalars()} if bids else {}
    )
    now = {
        (i, b): q
        for i, b, q in ctx.session.execute(
            select(StockLot.item_id, StockLot.batch_id, func.sum(StockLot.qty_left))
            .where(StockLot.warehouse_id == sc.warehouse_id, StockLot.item_id.in_(item_ids))
            .group_by(StockLot.item_id, StockLot.batch_id)
        ).all()
    }
    lines = []
    gains = losses = Z
    for ln in sc.lines:
        it = items[ln.item_id]
        diff = (ln.counted_qty - ln.book_qty) if ln.counted_qty is not None else None
        est = money(diff * (ln.rate or Z)) if diff is not None else None
        if sc.status == "posted":
            est = ln.value
        if est is not None:
            if est > 0:
                gains += est
            else:
                losses -= est
        current = now.get((ln.item_id, ln.batch_id), Z)
        lines.append(
            {
                "id": str(ln.id),
                "line_no": ln.line_no,
                "item_id": str(it.id),
                "sku": it.sku,
                "name": it.name,
                "uom": it.uom,
                "batch": batches.get(ln.batch_id) if ln.batch_id else None,
                "book_qty": ln.book_qty,
                "current_qty": current,
                "moved_since": current != ln.book_qty and sc.status != "posted",
                "counted_qty": ln.counted_qty,
                "difference": diff,
                "rate": ln.rate,
                "value": est,
                "notes": ln.notes,
            }
        )
    se = ctx.session.get(StockEntry, sc.stock_entry_id) if sc.stock_entry_id else None
    return {
        "id": str(sc.id),
        "number": sc.number,
        "date": sc.date,
        "warehouse": whs[sc.warehouse_id].code,
        "status": sc.status,
        "notes": sc.notes,
        "created_by": sc.created_by,
        "created_at": sc.created_at,
        "counted_by": sc.counted_by,
        "posted_by": sc.posted_by,
        "lines": lines,
        "totals": {
            "lines": len(lines),
            "counted": sum(1 for x in lines if x["counted_qty"] is not None),
            "differences": sum(1 for x in lines if x["difference"]),
            "gain_value": gains,
            "loss_value": losses,
            "net_value": gains - losses,
        },
        "stock_entry": {"id": str(se.id), "number": se.number} if se else None,
        "journals": _journals(ctx, "stock_entry", se.id) if se else [],
    }


def stock_statement(
    ctx: Ctx, *, start: date, end: date, warehouse: str | None = None, q: str | None = None
) -> dict[str, Any]:
    """Opening, receipts, issues and closing per item for a period, in quantity and value."""
    whs = _wh_map(ctx)
    wh_id = next((w.id for w in whs.values() if w.code == warehouse), None) if warehouse else None
    if warehouse and wh_id is None:
        raise NotFound(f"no warehouse {warehouse}")
    where = [StockMove.date <= end, *([StockMove.warehouse_id == wh_id] if wh_id else [])]
    before = StockMove.date < start
    inflow = (StockMove.date >= start) & ((StockMove.qty > 0) | ((StockMove.qty == 0) & (StockMove.value > 0)))
    outflow = (StockMove.date >= start) & ((StockMove.qty < 0) | ((StockMove.qty == 0) & (StockMove.value < 0)))
    rows = ctx.session.execute(
        select(
            StockMove.item_id,
            func.coalesce(func.sum(StockMove.qty).filter(before), 0),
            func.coalesce(func.sum(StockMove.value).filter(before), 0),
            func.coalesce(func.sum(StockMove.qty).filter(inflow), 0),
            func.coalesce(func.sum(StockMove.value).filter(inflow), 0),
            func.coalesce(func.sum(-StockMove.qty).filter(outflow), 0),
            func.coalesce(func.sum(-StockMove.value).filter(outflow), 0),
        )
        .where(*where)
        .group_by(StockMove.item_id)
    ).all()
    items = {i.id: i for i in ctx.session.execute(select(Item)).scalars()}
    out = []
    keys = ("opening_qty", "opening_value", "in_qty", "in_value", "out_qty", "out_value")
    tot = dict.fromkeys(("opening_value", "in_value", "out_value", "closing_value"), Z)
    for item_id, *vals in rows:
        it = items.get(item_id)
        if it is None or (q and q.lower() not in f"{it.sku} {it.name}".lower()):
            continue
        r = {k: Decimal(v) for k, v in zip(keys, vals, strict=True)}
        if not any(r.values()):
            continue
        r["closing_qty"] = r["opening_qty"] + r["in_qty"] - r["out_qty"]
        r["closing_value"] = r["opening_value"] + r["in_value"] - r["out_value"]
        for k in tot:
            tot[k] += r[k]
        out.append({"item_id": str(it.id), "sku": it.sku, "name": it.name, "uom": it.uom, **r})
    out.sort(key=lambda r: r["sku"])
    return {"start": start, "end": end, "warehouse": warehouse, "items": out, "totals": tot}


AGE_BUCKETS = ((0, 30, "0-30"), (31, 60, "31-60"), (61, 90, "61-90"), (91, 180, "91-180"), (181, None, "180+"))


def stock_ageing(ctx: Ctx, *, warehouse: str | None = None) -> dict[str, Any]:
    """Stock on hand by how long ago it was received, from the open lots. Under FIFO each lot
    keeps its own cost; under moving average every unit carries the warehouse's average."""
    whs = _wh_map(ctx)
    wh_id = next((w.id for w in whs.values() if w.code == warehouse), None) if warehouse else None
    if warehouse and wh_id is None:
        raise NotFound(f"no warehouse {warehouse}")
    fifo = ctx.config.inventory.valuation == "fifo"
    bins = {(b.item_id, b.warehouse_id): b for b in ctx.session.execute(select(StockBin)).scalars()}
    q = select(StockLot).where(StockLot.qty_left > 0)
    if wh_id:
        q = q.where(StockLot.warehouse_id == wh_id)
    items = {i.id: i for i in ctx.session.execute(select(Item)).scalars()}
    per: dict[uuid.UUID, dict[str, Any]] = {}
    labels = [b[2] for b in AGE_BUCKETS]
    totals = {lb: Z for lb in labels}
    for lot in ctx.session.execute(q).scalars():
        b = bins.get((lot.item_id, lot.warehouse_id))
        rate = lot.rate if fifo or b is None or b.qty <= 0 else b.value / b.qty
        age = (ctx.today - lot.date).days
        label = next(lb for lo, hi, lb in AGE_BUCKETS if age >= lo and (hi is None or age <= hi))
        it = items[lot.item_id]
        row = per.setdefault(
            it.id,
            {
                "item_id": str(it.id),
                "sku": it.sku,
                "name": it.name,
                "uom": it.uom,
                "qty": Z,
                "value": Z,
                "oldest_days": 0,
                "buckets": {lb: {"qty": Z, "value": Z} for lb in labels},
            },
        )
        v = money(lot.qty_left * rate)
        row["qty"] += lot.qty_left
        row["value"] += v
        row["oldest_days"] = max(row["oldest_days"], age)
        row["buckets"][label]["qty"] += lot.qty_left
        row["buckets"][label]["value"] += v
        totals[label] += v
    rows = sorted(per.values(), key=lambda r: -r["oldest_days"])
    return {
        "as_of": ctx.today,
        "warehouse": warehouse,
        "valuation": ctx.config.inventory.valuation,
        "buckets": labels,
        "items": rows,
        "totals": totals,
        "total_value": sum(totals.values(), Z),
    }


__all__ = [
    "batch_list",
    "get_entry",
    "held_map",
    "inspection_lot",
    "inspection_lots",
    "inspection_summary",
    "item_stock_map",
    "journal_sources",
    "list_entries",
    "shipped",
    "sold_below_cost",
    "stock_ageing",
    "stock_count",
    "stock_counts",
    "stock_ledger",
    "stock_statement",
    "stock_summary",
    "valuation_check",
    "warehouses",
]

_ = StockEntryLine  # imported for type completeness of the module's tables
