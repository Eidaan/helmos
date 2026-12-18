"""Quality inspection and physical inventory counts.

Inspection lots: a purchase receipt of an item marked for inspection lands in quality stock.
Someone inspects it and records one decision: accepted stock becomes free to use, rejected
stock is blocked until it goes back to the supplier (a purchase return) or is scrapped. The
decision moves no quantity, so the receipt's cost and any landed cost stay where they were.

* Scrap rejected stock: Dr stock written off, Cr inventory

Physical counts: opening a count freezes the book quantity of every item (and batch) in the
warehouse. The counted quantities are entered as they come in, and posting books the
differences (counted minus frozen book) as one adjustment entry with reason "count":
Dr or Cr inventory against stock adjustments.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select

from ...kernel.commands import command
from ...kernel.context import Ctx
from ...kernel.errors import InvalidInput, InvalidState, NotFound
from ...kernel.numbering import next_number
from ..ledger import service as gl
from ..o2c.models import Item
from . import commands as entries
from . import schemas as S
from . import service as st
from .models import Batch, InspectionLot, StockCount, StockCountLine, StockLot, Warehouse

Z = Decimal("0")


# ------------------------------------------------------------------ inspection lots


def _lot(ctx: Ctx, lot_id: uuid.UUID, *, lock: bool = False) -> InspectionLot:
    q = select(InspectionLot).where(InspectionLot.id == lot_id)
    if lock:
        q = q.with_for_update()
    lot = ctx.session.execute(q).scalar_one_or_none()
    if lot is None:
        raise NotFound("inspection lot not found")
    return lot


def _inspection_vars(ctx: Ctx, inp: S.RecordInspection) -> dict[str, Any]:
    lot = _lot(ctx, inp.lot_id)
    return {"rejected_value": st.money(inp.rejected_qty * lot.rate), "rejected_qty": inp.rejected_qty}


def _inspection_title(ctx: Ctx, inp: S.RecordInspection) -> str:
    lot = _lot(ctx, inp.lot_id)
    it = ctx.session.get(Item, lot.item_id)
    return f"Inspection {lot.number} of {it.sku if it else 'an item'}"


@command(
    "inv.record_inspection",
    stage="commit",
    doc_type="inspection_lot",
    rule_vars=_inspection_vars,
    title=_inspection_title,
)
def record_inspection(ctx: Ctx, inp: S.RecordInspection) -> dict[str, Any]:
    """Decide an inspection lot: accepted stock becomes free to use, rejected stock is blocked."""
    st.require_enabled(ctx)
    lot = _lot(ctx, inp.lot_id, lock=True)
    if lot.status != "open":
        raise InvalidState(f"{lot.number} is {lot.status}; a decision is recorded once")
    if inp.accepted_qty + inp.rejected_qty != lot.qty:
        raise InvalidInput(
            f"accepted and rejected must add up to the {st.fmt_qty(lot.qty)} in {lot.number}; "
            f"{st.fmt_qty(inp.accepted_qty + inp.rejected_qty)} given"
        )
    if inp.rejected_qty > 0 and not inp.defect and not any(c.result == "fail" for c in inp.checks):
        raise InvalidInput("say what was wrong with the rejected goods (a failed check or a defect)")
    held = list(
        ctx.session.execute(
            select(StockLot)
            .where(StockLot.move_id == lot.move_id, StockLot.stock_type == "quality", StockLot.qty_left > 0)
            .with_for_update()
        ).scalars()
    )
    if len(held) != 1 or held[0].qty_left != lot.qty or held[0].qty_in != lot.qty:
        raise InvalidState(f"the stock of {lot.number} is no longer all in quality inspection")
    q = held[0]
    if inp.rejected_qty == 0:
        q.stock_type = "unrestricted"
    elif inp.accepted_qty == 0:
        q.stock_type = "blocked"
    else:  # split the receipt's lot: same receipt, date and cost, two stock types
        q.qty_in = q.qty_left = inp.accepted_qty
        q.stock_type = "unrestricted"
        ctx.session.add(
            StockLot(
                tenant_id=ctx.tenant_id,
                item_id=q.item_id,
                warehouse_id=q.warehouse_id,
                batch_id=q.batch_id,
                date=q.date,
                rate=q.rate,
                qty_in=inp.rejected_qty,
                qty_left=inp.rejected_qty,
                move_id=q.move_id,
                stock_type="blocked",
            )
        )
    lot.accepted_qty = inp.accepted_qty
    lot.rejected_qty = inp.rejected_qty
    lot.checks = [c.model_dump() for c in inp.checks]
    lot.defect = inp.defect
    lot.notes = inp.notes
    lot.status = "decided"
    lot.decided_by = ctx.actor.key
    lot.decided_at = datetime.now(UTC)
    ctx.session.flush()
    return {
        "id": str(lot.id),
        "number": lot.number,
        "status": lot.status,
        "accepted_qty": lot.accepted_qty,
        "rejected_qty": lot.rejected_qty,
    }


def rejected_left(lot: InspectionLot) -> Decimal:
    """Rejected stock of a lot still blocked: not yet returned or scrapped."""
    return lot.rejected_qty - lot.scrapped_qty - lot.returned_qty


def _scrap_vars(ctx: Ctx, inp: S.ScrapRejected) -> dict[str, Any]:
    lot = _lot(ctx, inp.lot_id)
    # refuse an impossible scrap up front, so it never waits in the inbox for an approval
    if lot.status == "decided" and inp.qty > rejected_left(lot):
        raise InvalidInput(f"only {st.fmt_qty(rejected_left(lot))} of {lot.number} is still blocked")
    return {"value": st.money(inp.qty * lot.rate), "qty": inp.qty}


def _scrap_amount(ctx: Ctx, inp: S.ScrapRejected) -> Decimal | None:
    return _scrap_vars(ctx, inp)["value"]


@command(
    "inv.scrap_rejected",
    stage="commit",
    effect="destructive",
    doc_type="inspection_lot",
    rule_vars=_scrap_vars,
    amount=_scrap_amount,
)
def scrap_rejected(ctx: Ctx, inp: S.ScrapRejected) -> dict[str, Any]:
    """Write off rejected stock that will not go back to the supplier."""
    st.require_enabled(ctx)
    lot = _lot(ctx, inp.lot_id, lock=True)
    if lot.status != "decided":
        raise InvalidState(f"{lot.number} is {lot.status}; only rejected stock of a decided lot can be scrapped")
    left = rejected_left(lot)
    if inp.qty > left:
        raise InvalidInput(f"only {st.fmt_qty(left)} of {lot.number} is still blocked")
    on = inp.date or ctx.today
    if on > ctx.today or on < lot.date:
        raise InvalidInput("the scrap date must be between the inspection lot's date and today")
    it = ctx.session.get(Item, lot.item_id)
    wh = ctx.session.get(Warehouse, lot.warehouse_id)
    assert it is not None and wh is not None
    moves = st.issue(
        ctx,
        on=on,
        item=it,
        wh=wh,
        qty=inp.qty,
        src=st.Source("inspection_lot", lot.id, None),
        batch_id=lot.batch_id,
        allow_expired=True,
        types=("blocked",),
        from_move=lot.move_id,
    )
    value = -sum((m.value for m in moves), Z)
    m = ctx.config.coa.mapping
    je = gl.post(
        ctx,
        on=on,
        memo=f"Rejected stock scrapped from {lot.number}: {inp.reason}"[:500],
        lines=[gl.Line(st.write_off_account(ctx), debit=value), gl.Line(m["inventory"], credit=value)],
        source_type="inspection_lot",
        source_id=str(lot.id),
    )
    lot.scrapped_qty += inp.qty
    lot.scrap_entries = [
        *lot.scrap_entries,
        {
            "date": on.isoformat(),
            "qty": str(inp.qty),
            "value": str(value),
            "reason": inp.reason,
            "journal_entry_id": str(je.id),
            "by": ctx.actor.key,
        },
    ]
    ctx.session.flush()
    return {"id": str(lot.id), "number": lot.number, "scrapped_qty": lot.scrapped_qty, "value": value}


def open_lot_for(ctx: Ctx, stock_entry_id: uuid.UUID, item_id: uuid.UUID) -> InspectionLot | None:
    """The inspection lot a receipt opened for an item, if any (for purchase returns)."""
    return ctx.session.execute(
        select(InspectionLot)
        .where(
            InspectionLot.stock_entry_id == stock_entry_id,
            InspectionLot.item_id == item_id,
            InspectionLot.status != "cancelled",
        )
        .with_for_update()
    ).scalar_one_or_none()


# ------------------------------------------------------------------ physical counts


def _count(ctx: Ctx, count_id: uuid.UUID, *, lock: bool = False) -> StockCount:
    q = select(StockCount).where(StockCount.id == count_id)
    if lock:
        q = q.with_for_update()
    sc = ctx.session.execute(q).scalar_one_or_none()
    if sc is None:
        raise NotFound("stock count not found")
    return sc


@command("inv.create_stock_count", stage="draft", doc_type="stock_count")
def create_stock_count(ctx: Ctx, inp: S.CreateStockCount) -> dict[str, Any]:
    """Open a physical count of a warehouse and freeze the book quantities to count against."""
    st.require_enabled(ctx)
    on = inp.date or ctx.today
    if on > ctx.today:
        raise InvalidInput("a count cannot be dated in the future")
    gl.check_open(ctx, on)
    wh = st.warehouse(ctx, inp.warehouse)
    running = ctx.session.execute(
        select(StockCount.number).where(StockCount.warehouse_id == wh.id, StockCount.status.in_(("open", "counted")))
    ).first()
    if running:
        raise InvalidState(f"{running[0]} is still open for {wh.code}; post or cancel it first")
    # book quantity per item and batch, from the working lots (every stock type)
    rows = ctx.session.execute(
        select(StockLot.item_id, StockLot.batch_id, func.sum(StockLot.qty_left))
        .where(StockLot.warehouse_id == wh.id, StockLot.qty_left > 0)
        .group_by(StockLot.item_id, StockLot.batch_id)
    ).all()
    book: dict[uuid.UUID, dict[uuid.UUID | None, Decimal]] = defaultdict(dict)
    for item_id, batch_id, q in rows:
        book[item_id][batch_id] = q
    if inp.items is not None:
        wanted: list[Item] = []
        for i, ref in enumerate(inp.items, start=1):
            it = st.item_by_ref(ctx, ref.item_id, ref.sku)
            if not it.is_stock_item:
                raise InvalidInput(f"item {i}: {it.sku} is not a stocked item")
            if any(w.id == it.id for w in wanted):
                raise InvalidInput(f"item {i}: {it.sku} is listed twice")
            wanted.append(it)
    else:
        ids = list(book)
        wanted = list(ctx.session.execute(select(Item).where(Item.id.in_(ids))).scalars()) if ids else []
        if not wanted:
            raise InvalidState(f"{wh.code} holds no stock to count; list the items to count instead")
    wanted.sort(key=lambda it: it.sku)
    batch_no: dict[uuid.UUID, str] = {}
    all_batches = {b for per in book.values() for b in per if b is not None}
    if all_batches:
        batch_no = {
            b.id: b.number for b in ctx.session.execute(select(Batch).where(Batch.id.in_(all_batches))).scalars()
        }
    sc = StockCount(
        tenant_id=ctx.tenant_id,
        number=next_number(ctx, "stock_count", on),
        date=on,
        warehouse_id=wh.id,
        notes=inp.notes,
        created_by=ctx.actor.key,
    )
    n = 0
    for it in wanted:
        per = book.get(it.id) or {None: Z}
        if it.has_batch and list(per) == [None]:
            continue  # a batch item with no stock: nothing to count against
        rate = st.avg_cost(ctx, it, wh) or st.last_cost(ctx, it)
        for bid in sorted(per, key=lambda b: batch_no.get(b, "") if b else ""):
            n += 1
            sc.lines.append(
                StockCountLine(
                    tenant_id=ctx.tenant_id, line_no=n, item_id=it.id, batch_id=bid, book_qty=per[bid], rate=rate
                )
            )
    if not sc.lines:
        raise InvalidState("nothing to count: the listed items have no stock and no batches here")
    ctx.session.add(sc)
    ctx.session.flush()
    return {"id": str(sc.id), "number": sc.number, "status": sc.status, "lines": len(sc.lines)}


@command("inv.enter_counts", stage="draft", doc_type="stock_count")
def enter_counts(ctx: Ctx, inp: S.EnterCounts) -> dict[str, Any]:
    """Record counted quantities on a count's lines (in one go or in parts)."""
    st.require_enabled(ctx)
    sc = _count(ctx, inp.count_id, lock=True)
    if sc.status not in ("open", "counted"):
        raise InvalidState(f"{sc.number} is {sc.status}")
    by_id = {ln.id: ln for ln in sc.lines}
    seen: set[uuid.UUID] = set()
    for i, r in enumerate(inp.lines, start=1):
        ln = by_id.get(r.line_id)
        if ln is None:
            raise InvalidInput(f"line {i}: that line is not on {sc.number}")
        if r.line_id in seen:
            raise InvalidInput(f"line {i}: that line appears twice")
        seen.add(r.line_id)
        ln.counted_qty = r.counted_qty
        if r.notes:
            ln.notes = r.notes
    left = sum(1 for ln in sc.lines if ln.counted_qty is None)
    sc.status = "counted" if left == 0 else "open"
    sc.counted_by = ctx.actor.key
    return {"id": str(sc.id), "number": sc.number, "status": sc.status, "lines_left": left}


def _estimate(ctx: Ctx, sc: StockCount) -> dict[str, Decimal]:
    gains = losses = Z
    for ln in sc.lines:
        if ln.counted_qty is None:
            continue
        d = ln.counted_qty - ln.book_qty
        if d > 0:
            gains += st.money(d * (ln.rate or Z))
        elif d < 0:
            losses += st.money(-d * (ln.rate or Z))
    return {"gains": gains, "losses": losses}


def _post_vars(ctx: Ctx, inp: S.CountRef) -> dict[str, Any]:
    est = _estimate(ctx, _count(ctx, inp.count_id))
    return {"write_off_value": est["losses"], "gain_value": est["gains"], "value": est["gains"] + est["losses"]}


def _post_title(ctx: Ctx, inp: S.CountRef) -> str:
    sc = _count(ctx, inp.count_id)
    return f"Post count {sc.number} ({len(sc.lines)} line{'s' if len(sc.lines) != 1 else ''})"


@command(
    "inv.post_stock_count",
    stage="commit",
    doc_type="stock_count",
    rule_vars=_post_vars,
    amount=lambda ctx, inp: _post_vars(ctx, inp)["value"],
    title=_post_title,
)
def post_stock_count(ctx: Ctx, inp: S.CountRef) -> dict[str, Any]:
    """Book the count's differences (counted minus frozen book quantity) as one adjustment."""
    st.require_enabled(ctx)
    sc = _count(ctx, inp.count_id, lock=True)
    if sc.status != "counted":
        left = sum(1 for ln in sc.lines if ln.counted_qty is None)
        raise InvalidState(
            f"{sc.number} is {sc.status}" + (f"; {left} line{'s' if left != 1 else ''} still to count" if left else "")
        )
    wh = ctx.session.get(Warehouse, sc.warehouse_id)
    assert wh is not None
    bids = {ln.batch_id for ln in sc.lines if ln.batch_id}
    names = (
        {b.id: b.number for b in ctx.session.execute(select(Batch).where(Batch.id.in_(bids))).scalars()} if bids else {}
    )
    diffs: list[tuple[StockCountLine, Decimal]] = [
        (ln, (ln.counted_qty or Z) - ln.book_qty) for ln in sc.lines if (ln.counted_qty or Z) != ln.book_qty
    ]
    if diffs:
        entry = entries.create_stock_entry(
            ctx,
            S.CreateStockEntry(
                kind="adjustment",
                date=sc.date,
                warehouse=wh.code,
                reference=sc.number,
                reason=f"Physical count {sc.number}",
                reason_code="count",
                lines=[
                    S.EntryLineIn(
                        item_id=ln.item_id,
                        qty=d,
                        rate=ln.rate if d > 0 else None,
                        batch_no=names.get(ln.batch_id) if ln.batch_id else None,
                    )
                    for ln, d in diffs
                ],
            ),
        )
        entry_id = uuid.UUID(entry["id"])
        entries.submit_stock_entry(ctx, S.EntryRef(entry_id=entry_id))
        se = entries._entry(ctx, entry_id)
        for (ln, _), el in zip(diffs, se.lines, strict=True):
            ln.value = el.value
        sc.stock_entry_id = entry_id
    sc.gain_value = sum((ln.value for ln in sc.lines if ln.value > 0), Z)
    sc.loss_value = -sum((ln.value for ln in sc.lines if ln.value < 0), Z)
    sc.status = "posted"
    sc.posted_by = ctx.actor.key
    ctx.session.flush()
    return {
        "id": str(sc.id),
        "number": sc.number,
        "status": sc.status,
        "differences": len(diffs),
        "gain_value": sc.gain_value,
        "loss_value": sc.loss_value,
    }


@command("inv.cancel_stock_count", stage="draft", doc_type="stock_count")
def cancel_stock_count(ctx: Ctx, inp: S.CancelStockCount) -> dict[str, Any]:
    """Drop a count that has not been posted."""
    st.require_enabled(ctx)
    sc = _count(ctx, inp.count_id, lock=True)
    if sc.status not in ("open", "counted"):
        raise InvalidState(f"{sc.number} is {sc.status}")
    sc.status = "cancelled"
    sc.notes = (sc.notes + f" | Cancelled: {inp.reason}").strip(" |")
    return {"id": str(sc.id), "number": sc.number, "status": sc.status}
