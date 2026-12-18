"""Inventory agents: the reorder planner and the expiry watcher.

Both read the stock ledger and propose drafts only. A draft moves nothing: a storekeeper
checks it and submits it, and write-offs above the approval limit still wait for the finance
head. When purchasing is on and the item was bought before, the reorder planner drafts a
purchase order to the last supplier at the last rate; placing it stays a person's decision.
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any, ClassVar

from sqlalchemy import select

from ..kernel.models import InboxItem
from ..kernel.money import inr as _money
from ..kernel.text import count, days
from ..modules.inv import queries as IQ
from ..modules.inv.models import StockBin, StockEntry, StockEntryLine, Warehouse
from ..modules.inv.service import fmt_qty
from ..modules.o2c.models import Item
from ..modules.p2p.models import PurchaseOrder, PurchaseOrderLine
from .base import AgentCtx, Flag, Plan, Proposal, register

Z = Decimal("0")


def _open_flags(actx: AgentCtx, name: str) -> set[str]:
    return set(
        actx.ctx.session.execute(
            select(InboxItem.doc_id).where(
                InboxItem.status == "open", InboxItem.source == name, InboxItem.doc_id.is_not(None)
            )
        ).scalars()
    )


def _last_bought(actx: AgentCtx, item_id: uuid.UUID) -> tuple[PurchaseOrder, PurchaseOrderLine] | None:
    row = actx.ctx.session.execute(
        select(PurchaseOrder, PurchaseOrderLine)
        .join(PurchaseOrderLine, PurchaseOrderLine.po_id == PurchaseOrder.id)
        .where(PurchaseOrderLine.item_id == item_id, PurchaseOrder.status.not_in(("draft", "cancelled")))
        .order_by(PurchaseOrder.date.desc(), PurchaseOrder.number.desc())
        .limit(1)
    ).first()
    return (row[0], row[1]) if row else None


def _on_order(actx: AgentCtx) -> set[uuid.UUID]:
    """Items on a draft or open purchase order that has not all arrived."""
    return set(
        actx.ctx.session.execute(
            select(PurchaseOrderLine.item_id)
            .join(PurchaseOrder, PurchaseOrder.id == PurchaseOrderLine.po_id)
            .where(
                PurchaseOrder.status.in_(("draft", "open", "partly_received")),
                PurchaseOrderLine.received_qty < PurchaseOrderLine.qty,
            )
        ).scalars()
    )


def _drafts(actx: AgentCtx, kind: str) -> list[tuple[StockEntry, StockEntryLine]]:
    return list(
        actx.ctx.session.execute(
            select(StockEntry, StockEntryLine)
            .join(StockEntryLine, StockEntryLine.entry_id == StockEntry.id)
            .where(StockEntry.status == "draft", StockEntry.kind == kind)
        ).all()
    )


class ReorderPlanner:
    """Finds stock at or below its reorder level and either moves it from a warehouse that has
    plenty (a draft transfer) or flags it for ordering, with days of cover and lead time."""

    name: ClassVar[str] = "reorder_planner"
    reads_untrusted: ClassVar[bool] = False

    def plan(self, actx: AgentCtx) -> Plan:
        ctx = actx.ctx
        plan = Plan()
        if not ctx.config.inventory.enabled:
            plan.summary = "inventory is off for this company"
            return plan
        usage_days = int(actx.setting("usage_days", 30))
        default_lead = int(actx.setting("default_lead_time_days", 14))
        buffer_days = int(actx.setting("buffer_days", 7))

        seen = _open_flags(actx, self.name)
        pending = {(ln.item_id, se.to_warehouse_id) for se, ln in _drafts(actx, "transfer")}
        whs = {w.id: w for w in ctx.session.execute(select(Warehouse).where(Warehouse.is_active.is_(True))).scalars()}
        default_code = ctx.config.inventory.default_warehouse
        default_id = next((w.id for w in whs.values() if w.code == default_code), None)
        bins: dict[uuid.UUID, dict[uuid.UUID, Decimal]] = {}
        for b in ctx.session.execute(select(StockBin)).scalars():
            if b.warehouse_id in whs:
                bins.setdefault(b.item_id, {})[b.warehouse_id] = b.qty
        items = list(
            ctx.session.execute(
                select(Item).where(Item.is_stock_item.is_(True), Item.is_active.is_(True)).order_by(Item.sku)
            ).scalars()
        )
        per_wh_use = {wid: IQ.shipped(ctx, days=usage_days, warehouse_id=wid) for wid in whs}
        buying = ctx.config.purchasing.enabled
        on_order = _on_order(actx) if buying else set()

        for it in items:
            held = bins.get(it.id, {})
            # Levels apply where the item is sold from: the default warehouse and any that shipped it lately.
            places = {w for w in held if per_wh_use[w].get(it.id)} | ({default_id} if default_id else set())
            for wid in sorted(places, key=lambda w: whs[w].code):
                qty = held.get(wid, Z)
                daily = per_wh_use[wid].get(it.id, Z) / usage_days if usage_days else Z
                lead = it.lead_time_days if it.lead_time_days is not None else default_lead
                cover = int(qty / daily) if daily > 0 else None
                if it.reorder_level is not None:
                    short = qty <= it.reorder_level
                else:
                    # No level set: only speak up when sales would empty it before a new lot arrives.
                    short = daily > 0 and cover is not None and cover <= lead + buffer_days
                if not short:
                    continue
                wh = whs[wid]
                key = f"reorder:{it.id}:{wh.code}"
                if key in seen or (it.id, wid) in pending:
                    continue
                level = it.reorder_level or (daily * (lead + buffer_days))
                want = it.reorder_qty or max(level * 2 - qty, Z)
                want = want.quantize(Decimal("1")) if want >= 1 else want
                cover_txt = f"about {cover} days of cover at recent sales" if cover is not None else "no recent sales"
                ev: dict[str, Any] = {
                    "sku": it.sku,
                    "warehouse": wh.code,
                    "qty": qty,
                    "reorder_level": it.reorder_level,
                    "reorder_qty": it.reorder_qty,
                    "daily_usage": daily.quantize(Decimal("0.001")),
                    "days_of_cover": cover,
                    "lead_time_days": lead,
                }
                # A warehouse with more than its own level plus what is needed can spare some.
                donor, spare = None, Z
                for other, oq in held.items():
                    if other == wid:
                        continue
                    o_daily = per_wh_use[other].get(it.id, Z) / usage_days if usage_days else Z
                    keep = it.reorder_level if it.reorder_level is not None else o_daily * (lead + buffer_days)
                    can = oq - keep
                    if can > spare:
                        donor, spare = other, can
                move = min(want, spare).quantize(Decimal("1"), rounding="ROUND_DOWN") if spare > 0 else Z
                if donor is not None and move > 0:
                    src = whs[donor]
                    plan.proposals.append(
                        Proposal(
                            "inv.create_stock_entry",
                            {
                                "kind": "transfer",
                                "from_warehouse": src.code,
                                "to_warehouse": wh.code,
                                "reason": f"Restock {it.sku} in {wh.code}: {fmt_qty(qty)} {it.uom} left",
                                "lines": [{"sku": it.sku, "qty": str(move)}],
                            },
                            confidence=0.85,
                            reason=(
                                f"{it.sku} is down to {fmt_qty(qty)} {it.uom} in {wh.code} ({cover_txt}); "
                                f"{src.code} holds {fmt_qty(held[donor])} and can spare {fmt_qty(move)}"
                            ),
                            title=f"Move {fmt_qty(move)} {it.uom} of {it.sku} from {src.code} to {wh.code}",
                            evidence=ev | {"from": src.code, "spare": spare},
                        )
                    )
                    pending.add((it.id, wid))
                elif buying and it.id in on_order:
                    continue  # already on a purchase order that has not all arrived
                elif buying and (last := _last_bought(actx, it.id)) is not None:
                    po, pl = last
                    plan.proposals.append(
                        Proposal(
                            "p2p.create_purchase_order",
                            {
                                "supplier_id": str(po.supplier_id),
                                "warehouse": wh.code,
                                "notes": f"Reorder: {it.sku} down to {fmt_qty(qty)} {it.uom} in {wh.code}",
                                "source": "agent",
                                "lines": [{"sku": it.sku, "qty": str(want), "rate": str(pl.rate)}],
                            },
                            confidence=0.85 if it.reorder_level is not None else 0.7,
                            reason=(
                                f"{it.sku} is down to {fmt_qty(qty)} {it.uom} in {wh.code} ({cover_txt}). "
                                f"Last bought on {po.number} at {_money(pl.rate)} a unit."
                            ),
                            title=f"Draft a purchase order for {fmt_qty(want)} {it.uom} of {it.sku}",
                            evidence=ev | {"suggested_qty": want, "last_order": po.number, "last_rate": pl.rate},
                        )
                    )
                    on_order.add(it.id)
                else:
                    when = ""
                    if cover is not None and cover <= lead:
                        when = f" A new lot takes about {lead} days, so {wh.code} may run out before it arrives."
                    plan.flags.append(
                        Flag(
                            f"Reorder {it.sku} for {wh.code}",
                            f"{it.name} is at {fmt_qty(qty)} {it.uom} in {wh.code}, {cover_txt}. "
                            f"Suggested order: {fmt_qty(want)} {it.uom}.{when}",
                            0.9 if it.reorder_level is not None else 0.7,
                            ev | {"suggested_qty": want},
                            "item",
                            key,
                        )
                    )
                    seen.add(key)
        plan.summary = f"{count(len(plan.proposals), 'draft')}, {count(len(plan.flags), 'item')} to reorder"
        return plan


class ExpiryWatcher:
    """Watches batch expiry dates: warns ahead of time when stock will not sell in time and
    drafts a write-off for stock already past its date."""

    name: ClassVar[str] = "expiry_watcher"
    reads_untrusted: ClassVar[bool] = False

    def plan(self, actx: AgentCtx) -> Plan:
        ctx = actx.ctx
        plan = Plan()
        if not ctx.config.inventory.enabled:
            plan.summary = "inventory is off for this company"
            return plan
        warn_days = int(actx.setting("warn_days", 45))
        usage_days = int(actx.setting("usage_days", 30))
        seen = _open_flags(actx, self.name)
        drafted = {(ln.item_id, ln.batch_no, se.to_warehouse_id) for se, ln in _drafts(actx, "adjustment")}
        whs = {w.code: w for w in ctx.session.execute(select(Warehouse)).scalars()}
        use = {w.id: IQ.shipped(ctx, days=usage_days, warehouse_id=w.id) for w in whs.values()}
        items = {i.id: i for i in ctx.session.execute(select(Item).where(Item.has_batch.is_(True))).scalars()}
        avg = {
            (b.item_id, b.warehouse_id): b.value / b.qty
            for b in ctx.session.execute(select(StockBin).where(StockBin.qty > 0)).scalars()
        }
        expired = 0
        for b in IQ.batch_list(ctx, within_days=warn_days)["batches"]:
            if b["days_left"] is None or b["warehouse"] is None:
                continue
            it = items.get(uuid.UUID(b["item_id"]))
            if it is None:
                continue
            wh = whs[b["warehouse"]]
            qty: Decimal = b["qty"]
            worth = (avg.get((it.id, wh.id), Z) * qty).quantize(Decimal("0.01"))
            ev = {
                "sku": it.sku,
                "batch": b["batch"],
                "warehouse": wh.code,
                "qty": qty,
                "expiry_date": b["expiry_date"],
                "days_left": b["days_left"],
                "approx_value": worth,
            }
            if b["days_left"] < 0:
                expired += 1
                if (it.id, b["batch"], wh.id) in drafted:
                    continue
                plan.proposals.append(
                    Proposal(
                        "inv.create_stock_entry",
                        {
                            "kind": "adjustment",
                            "warehouse": wh.code,
                            "reason": f"Write off batch {b['batch']} of {it.sku}, expired on {b['expiry_date']}",
                            "lines": [{"sku": it.sku, "batch_no": b["batch"], "qty": str(-qty)}],
                        },
                        confidence=0.9,
                        reason=f"Batch {b['batch']} expired {days(-b['days_left'])} ago and cannot be shipped",
                        title=f"Write off expired {it.sku} batch {b['batch']} ({fmt_qty(qty)} {it.uom})",
                        evidence=ev,
                    )
                )
                continue
            key = f"batch:{b['batch_id']}:{wh.code}"
            if key in seen:
                continue
            daily = use[wh.id].get(it.id, Z) / usage_days if usage_days else Z
            sells = daily * b["days_left"]
            if sells >= qty:
                continue  # it will sell before its date at the current pace
            left = qty - sells
            pace = (
                f"At recent sales about {fmt_qty(left.quantize(Decimal('1')))} {it.uom} would be left on that day."
                if daily > 0
                else "Nothing of it has sold in the last month."
            )
            plan.flags.append(
                Flag(
                    f"{it.sku} batch {b['batch']} expires in {b['days_left']} days",
                    f"{fmt_qty(qty)} {it.uom} in {wh.code} (about {_money(worth)}) expire on {b['expiry_date']}. "
                    f"{pace} Ship this batch first, or plan an offer.",
                    0.85,
                    ev | {"unsold_at_expiry": left.quantize(Decimal("0.001"))},
                    "batch",
                    key,
                )
            )
            seen.add(key)
        plan.summary = f"{len(plan.flags)} batch(es) at risk, {expired} expired"
        return plan


register(ReorderPlanner())
register(ExpiryWatcher())
