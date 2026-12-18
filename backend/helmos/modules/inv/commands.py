"""Inventory commands.

Stock entry lifecycle: draft -> submitted -> cancelled. Submitting moves stock and posts its
value to the ledger; cancelling reverses both, and is allowed only while nothing else has
moved the same items since (otherwise post a correcting entry).

Ledger postings (account keys from the chart of accounts mapping):

* Receipt for a purchase: Dr inventory, Cr goods received not invoiced (cleared by the bill)
* Opening stock: Dr inventory, Cr opening balances
* Adjustment: the difference between inventory and stock adjustments, either way; losses
  for damaged, expired or lost stock go to stock written off instead
* Quality: a purchase receipt of an item marked for inspection lands in quality stock (still
  Dr inventory, Cr goods received not invoiced) and opens an inspection lot
* Transfer: no posting, stock stays at the same cost
* Delivery (in Order-to-Cash): Dr cost of goods sold, Cr inventory
"""

from __future__ import annotations

import uuid
from collections import Counter
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select

from ...kernel.commands import command
from ...kernel.context import Ctx
from ...kernel.errors import InvalidInput, InvalidState, NotFound
from ...kernel.numbering import next_number
from ...kernel.text import count
from ..ledger import service as gl
from ..o2c.models import Delivery, Item
from . import schemas as S
from . import service as st
from .models import InspectionLot, StockBin, StockEntry, StockEntryLine, StockMove, Warehouse

Z = Decimal("0")
KIND_LABEL = {"receipt": "Receipt", "transfer": "Transfer", "adjustment": "Adjustment"}


def _entry(ctx: Ctx, entry_id: uuid.UUID, *, lock: bool = False) -> StockEntry:
    q = select(StockEntry).where(StockEntry.id == entry_id)
    if lock:
        q = q.with_for_update()
    se = ctx.session.execute(q).scalar_one_or_none()
    if se is None:
        raise NotFound("stock entry not found")
    return se


# ------------------------------------------------------------------ warehouses


@command("inv.create_warehouse", stage="draft", doc_type="warehouse")
def create_warehouse(ctx: Ctx, inp: S.CreateWarehouse) -> dict[str, Any]:
    """Add a warehouse (a godown, a shop's back room, a third-party store)."""
    st.require_enabled(ctx)
    if ctx.session.execute(select(Warehouse.id).where(Warehouse.code == inp.code)).first():
        raise InvalidState(f"warehouse {inp.code} already exists")
    wh = Warehouse(tenant_id=ctx.tenant_id, code=inp.code, name=inp.name, address=inp.address)
    ctx.session.add(wh)
    ctx.session.flush()
    return {"id": str(wh.id), "code": wh.code}


@command("inv.update_warehouse", stage="draft", doc_type="warehouse")
def update_warehouse(ctx: Ctx, inp: S.UpdateWarehouse) -> dict[str, Any]:
    """Rename a warehouse, change its address, or close it once it is empty."""
    st.require_enabled(ctx)
    wh = st.warehouse(ctx, inp.code, active=False)
    if inp.is_active is False and wh.is_active:
        held = ctx.session.execute(
            select(func.count()).select_from(StockBin).where(StockBin.warehouse_id == wh.id, StockBin.qty > 0)
        ).scalar_one()
        if held:
            raise InvalidState(f"{wh.code} still holds stock of {count(held, 'item')}; move or write it off first")
        if ctx.config.inventory.default_warehouse == wh.code:
            raise InvalidState(f"{wh.code} is the default warehouse; choose another default first")
    if inp.name is not None:
        wh.name = inp.name
    if inp.address is not None:
        wh.address = inp.address
    if inp.is_active is not None:
        wh.is_active = inp.is_active
    return {"id": str(wh.id), "code": wh.code, "is_active": wh.is_active}


# ------------------------------------------------------------------ item settings


@command("inv.set_item_stock", stage="draft", doc_type="item")
def set_item_stock(ctx: Ctx, inp: S.SetItemStock) -> dict[str, Any]:
    """Set how an item is stocked: tracked or not, by batch, shelf life and reorder point."""
    st.require_enabled(ctx)
    it = st.item_by_ref(ctx, inp.item_id, inp.sku)
    changing_kind = (inp.is_stock_item is not None and inp.is_stock_item != it.is_stock_item) or (
        inp.has_batch is not None and inp.has_batch != it.has_batch
    )
    if changing_kind:
        moved = ctx.session.execute(select(StockMove.id).where(StockMove.item_id == it.id).limit(1)).first()
        if moved:
            raise InvalidState(
                f"{it.sku} already has stock history; whether it is stocked or batch-tracked cannot change now"
            )
    for field in (
        "is_stock_item",
        "has_batch",
        "shelf_life_days",
        "reorder_level",
        "reorder_qty",
        "lead_time_days",
        "inspect_on_receipt",
    ):
        v = getattr(inp, field)
        if v is not None:
            setattr(it, field, v)
    if it.reorder_qty is not None and it.reorder_level is None:
        raise InvalidInput("set a reorder level along with the reorder quantity")
    return {
        "id": str(it.id),
        "sku": it.sku,
        "is_stock_item": it.is_stock_item,
        "has_batch": it.has_batch,
        "reorder_level": it.reorder_level,
        "reorder_qty": it.reorder_qty,
        "inspect_on_receipt": it.inspect_on_receipt,
    }


# ------------------------------------------------------------------ stock entries


def _check_lines(ctx: Ctx, kind: str, inp: S.CreateStockEntry) -> list[tuple[Item, S.EntryLineIn]]:
    out: list[tuple[Item, S.EntryLineIn]] = []
    for i, ln in enumerate(inp.lines, start=1):
        it = st.item_by_ref(ctx, ln.item_id, ln.sku)
        if not it.is_stock_item:
            raise InvalidInput(f"line {i}: {it.sku} is not a stocked item")
        if kind in ("receipt", "transfer") and (ln.counted_qty is not None or ln.qty is None or ln.qty <= 0):
            raise InvalidInput(f"line {i}: a {kind} needs a positive qty")
        if kind == "receipt":
            if ln.rate is None:
                raise InvalidInput(f"line {i}: give the unit cost (rate) of {it.sku}")
            if it.has_batch and not ln.batch_no:
                raise InvalidInput(f"line {i}: {it.sku} is tracked by batch; give a batch number")
        else:
            if (ln.mfg_date or ln.expiry_date) and kind == "transfer":
                raise InvalidInput(f"line {i}: dates belong to the receipt that created the batch")
        if kind == "adjustment" and it.has_batch and not ln.batch_no:
            raise InvalidInput(f"line {i}: {it.sku} is counted by batch; give the batch number")
        if not it.has_batch and ln.batch_no:
            raise InvalidInput(f"line {i}: {it.sku} is not tracked by batch")
        out.append((it, ln))
    dupes = [k for k, n in Counter((it.id, ln.batch_no) for it, ln in out).items() if n > 1]
    if dupes:
        raise InvalidInput("each item (and batch) can appear only once in an entry; combine the lines")
    return out


@command("inv.create_stock_entry", stage="draft", doc_type="stock_entry")
def create_stock_entry(ctx: Ctx, inp: S.CreateStockEntry) -> dict[str, Any]:
    """Draft a receipt, a transfer between warehouses, or a stock adjustment. Nothing moves until it is submitted."""
    st.require_enabled(ctx)
    on = inp.date or ctx.today
    if on > ctx.today:
        raise InvalidInput("a stock entry cannot be dated in the future")
    src = dst = None
    if inp.kind == "transfer":
        if not inp.from_warehouse or not inp.to_warehouse:
            raise InvalidInput("a transfer needs from_warehouse and to_warehouse")
        if inp.from_warehouse == inp.to_warehouse:
            raise InvalidInput("a transfer must go to a different warehouse")
        if inp.warehouse:
            raise InvalidInput("use from_warehouse and to_warehouse for a transfer, not warehouse")
        src, dst = st.warehouse(ctx, inp.from_warehouse), st.warehouse(ctx, inp.to_warehouse)
    else:
        if inp.from_warehouse or inp.to_warehouse:
            raise InvalidInput(f"a {inp.kind} uses warehouse, not from_warehouse or to_warehouse")
        dst = st.warehouse(ctx, inp.warehouse)
    if inp.kind == "receipt":
        purpose = inp.purpose or "purchase"
    elif inp.purpose:
        raise InvalidInput("purpose applies to receipts only")
    else:
        purpose = None
    if inp.kind == "adjustment" and len(inp.reason) < 5:
        raise InvalidInput("say why the stock is being adjusted (reason)")
    if inp.kind != "adjustment" and inp.reason_code:
        raise InvalidInput("reason_code applies to adjustments only")
    reason_code = (inp.reason_code or "other") if inp.kind == "adjustment" else None
    lines = _check_lines(ctx, inp.kind, inp)
    se = StockEntry(
        tenant_id=ctx.tenant_id,
        number=next_number(ctx, "stock_entry", on),
        kind=inp.kind,
        purpose=purpose,
        date=on,
        from_warehouse_id=src.id if src else None,
        to_warehouse_id=dst.id if dst else None,
        supplier=inp.supplier,
        reference=inp.reference,
        reason=inp.reason,
        reason_code=reason_code,
        created_by=ctx.actor.key,
    )
    for i, (it, ln) in enumerate(lines, start=1):
        se.lines.append(
            StockEntryLine(
                tenant_id=ctx.tenant_id,
                line_no=i,
                item_id=it.id,
                qty=ln.qty,
                counted_qty=ln.counted_qty,
                rate=ln.rate,
                batch_no=ln.batch_no,
                mfg_date=ln.mfg_date,
                expiry_date=ln.expiry_date,
            )
        )
    ctx.session.add(se)
    ctx.session.flush()
    return {"id": str(se.id), "number": se.number, "kind": se.kind, "status": se.status}


def _wh(ctx: Ctx, wid: uuid.UUID | None) -> Warehouse:
    wh = ctx.session.get(Warehouse, wid) if wid else None
    if wh is None:
        raise InvalidState("the entry's warehouse no longer exists")
    return wh


def _change(ctx: Ctx, se: StockEntry, ln: StockEntryLine, it: Item, wh: Warehouse) -> Decimal:
    """The signed quantity change an adjustment line makes now."""
    if ln.qty is not None:
        return ln.qty
    assert ln.counted_qty is not None
    if ln.batch_no:
        bt = st.batch(ctx, it, ln.batch_no)
        have = st.batch_qty(ctx, it, wh, bt.id) if bt else Z
    else:
        have = st.bin_for(ctx, it, wh, lock=False).qty
    return ln.counted_qty - have


def _estimate(ctx: Ctx, se: StockEntry) -> dict[str, Decimal]:
    """Value of the entry if submitted now, split into gains and losses (for approval rules)."""
    value = gains = losses = Z
    for ln in se.lines:
        it = ctx.session.get(Item, ln.item_id)
        assert it is not None
        if se.kind == "receipt":
            value += st.money((ln.qty or Z) * (ln.rate or Z))
        elif se.kind == "transfer":
            value += st.estimate_issue(ctx, it, _wh(ctx, se.from_warehouse_id), ln.qty or Z)
        else:
            wh = _wh(ctx, se.to_warehouse_id)
            d = _change(ctx, se, ln, it, wh)
            if d > 0:
                rate = ln.rate if ln.rate is not None else (st.avg_cost(ctx, it, wh) or Z)
                gains += st.money(d * rate)
            elif d < 0:
                losses += st.estimate_issue(ctx, it, wh, -d)
    if se.kind == "adjustment":
        value = gains + losses
    return {"value": value, "gains": gains, "write_off": losses}


def _submit_vars(ctx: Ctx, inp: S.EntryRef) -> dict[str, Any]:
    se = _entry(ctx, inp.entry_id)
    est = _estimate(ctx, se)
    return {
        "kind": se.kind,
        "purpose": se.purpose or "",
        "value": est["value"],
        "write_off_value": est["write_off"],
        "gain_value": est["gains"],
        "lines": len(se.lines),
    }


def _submit_amount(ctx: Ctx, inp: S.EntryRef) -> Decimal | None:
    return _estimate(ctx, _entry(ctx, inp.entry_id))["value"]


def _submit_title(ctx: Ctx, inp: S.EntryRef) -> str:
    se = _entry(ctx, inp.entry_id)
    label = KIND_LABEL[se.kind] if se.purpose != "opening" else "Opening stock"
    return f"{label} {se.number} ({len(se.lines)} line{'s' if len(se.lines) != 1 else ''})"


@command(
    "inv.submit_stock_entry",
    stage="commit",
    doc_type="stock_entry",
    rule_vars=_submit_vars,
    amount=_submit_amount,
    title=_submit_title,
)
def submit_stock_entry(ctx: Ctx, inp: S.EntryRef) -> dict[str, Any]:
    """Move the stock and post its value to the ledger."""
    st.require_enabled(ctx)
    se = _entry(ctx, inp.entry_id, lock=True)
    if se.status != "draft":
        raise InvalidState(f"{se.number} is {se.status}")
    total = gains = losses = Z
    for ln in se.lines:
        it = ctx.session.get(Item, ln.item_id)
        assert it is not None
        src = st.Source("stock_entry", se.id, ln.id)
        if se.kind == "receipt":
            wh = _wh(ctx, se.to_warehouse_id)
            bt = (
                st.ensure_batch(ctx, it, ln.batch_no, on=se.date, mfg=ln.mfg_date, expiry=ln.expiry_date)
                if ln.batch_no
                else None
            )
            inspect = se.purpose == "purchase" and it.inspect_on_receipt
            mv = st.receive(
                ctx,
                on=se.date,
                item=it,
                wh=wh,
                qty=ln.qty or Z,
                rate=ln.rate or Z,
                src=src,
                batch_id=bt.id if bt else None,
                stock_type="quality" if inspect else "unrestricted",
            )
            if inspect:
                ctx.session.add(
                    InspectionLot(
                        tenant_id=ctx.tenant_id,
                        number=next_number(ctx, "inspection_lot", se.date),
                        date=se.date,
                        item_id=it.id,
                        warehouse_id=wh.id,
                        batch_id=mv.batch_id,
                        move_id=mv.id,
                        stock_entry_id=se.id,
                        supplier=se.supplier,
                        reference=se.reference,
                        qty=mv.qty,
                        rate=mv.rate,
                        created_by=ctx.actor.key,
                    )
                )
            ln.value = mv.value
            total += mv.value
        elif se.kind == "transfer":
            src_wh, dst_wh = _wh(ctx, se.from_warehouse_id), _wh(ctx, se.to_warehouse_id)
            bid = None
            if ln.batch_no:
                bt = st.batch(ctx, it, ln.batch_no)
                if bt is None:
                    raise InvalidInput(f"{it.sku} has no batch {ln.batch_no}")
                bid = bt.id
            outs = st.issue(
                ctx,
                on=se.date,
                item=it,
                wh=src_wh,
                qty=ln.qty or Z,
                src=src,
                batch_id=bid,
                allow_expired=bid is not None,
            )
            for mv in outs:  # each batch arrives as it left, at the cost it left at
                st.receive(
                    ctx,
                    on=se.date,
                    item=it,
                    wh=dst_wh,
                    qty=-mv.qty,
                    rate=mv.rate,
                    value=-mv.value,
                    src=src,
                    batch_id=mv.batch_id,
                )
            ln.value = -sum((m.value for m in outs), Z)
            total += ln.value
        else:
            wh = _wh(ctx, se.to_warehouse_id)
            d = _change(ctx, se, ln, it, wh)
            if ln.counted_qty is not None:
                ln.qty = d  # record what the count changed
            if d > 0:
                bt = (
                    st.ensure_batch(ctx, it, ln.batch_no, on=se.date, mfg=ln.mfg_date, expiry=ln.expiry_date)
                    if ln.batch_no
                    else None
                )
                rate = ln.rate if ln.rate is not None else st.avg_cost(ctx, it, wh)
                if rate is None:
                    raise InvalidInput(f"{it.sku} has no stock in {wh.code} to take a cost from; give a rate")
                mv = st.receive(
                    ctx, on=se.date, item=it, wh=wh, qty=d, rate=rate, src=src, batch_id=bt.id if bt else None
                )
                ln.value = mv.value
                gains += mv.value
            elif d < 0:
                bid = None
                if ln.batch_no:
                    bt = st.batch(ctx, it, ln.batch_no)
                    if bt is None:
                        raise InvalidInput(f"{it.sku} has no batch {ln.batch_no}")
                    bid = bt.id
                outs = st.issue(ctx, on=se.date, item=it, wh=wh, qty=-d, src=src, batch_id=bid, allow_expired=True)
                ln.value = sum((m.value for m in outs), Z)
                losses -= ln.value
            total += ln.value
    if se.kind == "adjustment" and gains == 0 and losses == 0:
        raise InvalidState(f"{se.number} changes nothing: the counts already match the books")
    label = KIND_LABEL[se.kind]
    if se.kind == "receipt":
        credit = "opening_balance" if se.purpose == "opening" else "grni"
        memo = ("Opening stock" if se.purpose == "opening" else "Goods received") + f" on {se.number}"
        if se.supplier:
            memo += f" from {se.supplier}"
        se.journal_entry_id = st.post_cost(
            ctx,
            on=se.date,
            memo=memo,
            debit="inventory",
            credit=credit,
            amount=total,
            source_type="stock_entry",
            source_id=str(se.id),
        )
    elif se.kind == "adjustment":
        memo = f"{label} {se.number}: {se.reason}"[:500]
        if se.reason_code in st.WRITE_OFF_REASONS and losses:
            je = gl.post(
                ctx,
                on=se.date,
                memo=memo,
                lines=st.adjustment_lines(ctx, gains=gains, losses=losses),
                source_type="stock_entry",
                source_id=str(se.id),
            )
            se.journal_entry_id = je.id
        else:
            se.journal_entry_id = st.post_cost(
                ctx,
                on=se.date,
                memo=memo,
                debit="inventory",
                credit="stock_adjustment",
                amount=gains - losses,
                source_type="stock_entry",
                source_id=str(se.id),
            )
    se.value = total if se.kind != "adjustment" else gains - losses
    se.status = "submitted"
    return {"id": str(se.id), "number": se.number, "status": se.status, "value": se.value}


def _cancel_vars(ctx: Ctx, inp: S.CancelStockEntry) -> dict[str, Any]:
    se = _entry(ctx, inp.entry_id)
    return {"was_submitted": se.status == "submitted", "kind": se.kind, "value": abs(se.value)}


@command("inv.cancel_stock_entry", stage="commit", effect="destructive", doc_type="stock_entry", rule_vars=_cancel_vars)
def cancel_stock_entry(ctx: Ctx, inp: S.CancelStockEntry) -> dict[str, Any]:
    """Discard a draft, or reverse a submitted entry's stock and ledger postings."""
    st.require_enabled(ctx)
    se = _entry(ctx, inp.entry_id, lock=True)
    if se.status == "cancelled":
        raise InvalidState(f"{se.number} is already cancelled")
    if se.status == "draft":
        se.status = "cancelled"
        se.reason = (se.reason + f" | Discarded: {inp.reason}").strip(" |")
        return {"id": str(se.id), "number": se.number, "status": se.status}
    on = inp.date or ctx.today
    if on > ctx.today:
        raise InvalidInput("a cancellation cannot be dated in the future")
    if on < se.date:
        raise InvalidInput(f"cancel on {se.date.isoformat()} or later")
    lots = list(
        ctx.session.execute(
            select(InspectionLot).where(InspectionLot.stock_entry_id == se.id).with_for_update()
        ).scalars()
    )
    decided = [lot.number for lot in lots if lot.status == "decided"]
    if decided:
        raise InvalidState(
            f"{se.number} has been inspected ({', '.join(decided)}); return the goods to the supplier instead"
        )
    st.reverse_source(ctx, "stock_entry", se.id, on=on)
    for lot in lots:
        lot.status = "cancelled"
        lot.notes = (lot.notes + f" | Receipt {se.number} cancelled").strip(" |")
    if se.journal_entry_id:
        gl.reverse(ctx, se.journal_entry_id, on=on, memo=f"Cancelled {se.number}: {inp.reason}"[:500])
    se.status = "cancelled"
    se.reason = (se.reason + f" | Cancelled: {inp.reason}").strip(" |")
    return {"id": str(se.id), "number": se.number, "status": se.status}


def delivery_cost(ctx: Ctx, dn: Delivery) -> Decimal:
    """Hook for Order-to-Cash: ship a delivery from stock and post its cost."""
    if not st.enabled(ctx):
        return Z
    return st.ship_delivery(ctx, dn)
