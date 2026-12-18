"""The stock engine: every quantity that moves goes through :func:`receive` or :func:`issue`.

Rules it keeps:

* Stock never goes negative (also a database check on ``stock_bins``).
* Moves for one item in one warehouse are posted in date order. A back-dated move after a
  later one would change costs that were already posted, so it is refused.
* Closed books are closed for stock too.
* Batched items leave earliest expiry first, and expired batches are never picked on their own.
* Value follows the company's valuation method: moving average (bin value / bin quantity) or
  FIFO (the cost of the oldest lots used). When a bin empties, its whole remaining value goes
  with the last unit, so no stray paise stay behind.
"""

from __future__ import annotations

import uuid
from collections import OrderedDict
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import case, func, select

from ...kernel.context import Ctx
from ...kernel.errors import InvalidInput, InvalidState
from ..ledger import service as gl
from ..ledger.models import Account
from ..o2c.models import Item
from .models import Batch, StockBin, StockLot, StockMove, Warehouse

Z = Decimal("0")
STOCK_TYPES = ("unrestricted", "quality", "blocked")
TYPE_LABEL = {"unrestricted": "free", "quality": "in quality inspection", "blocked": "blocked"}
# Adjustment reasons whose losses are written off rather than booked as count differences.
WRITE_OFF_REASONS = ("damaged", "expired", "lost")
REASON_LABEL = {
    "count": "Count difference",
    "damaged": "Damaged",
    "expired": "Expired",
    "lost": "Lost or stolen",
    "found": "Found",
    "other": "Other",
}
CENT = Decimal("0.01")
UNIT = Decimal("0.0001")


def money(v: Decimal) -> Decimal:
    return v.quantize(CENT, rounding=ROUND_HALF_UP)


def unit(v: Decimal) -> Decimal:
    return v.quantize(UNIT, rounding=ROUND_HALF_UP)


def fmt_qty(q: Decimal) -> str:
    return f"{q.normalize():f}"


@dataclass(frozen=True)
class Source:
    type: str  # stock_entry | delivery
    id: uuid.UUID
    line_id: uuid.UUID | None = None


# ------------------------------------------------------------------ lookups


def enabled(ctx: Ctx) -> bool:
    return ctx.config.inventory.enabled


def require_enabled(ctx: Ctx) -> None:
    if not enabled(ctx):
        raise InvalidState("this company does not keep inventory; turn it on in the company settings first")


def warehouse(ctx: Ctx, code: str | None, *, active: bool = True) -> Warehouse:
    """A warehouse by code, or the default one when ``code`` is None."""
    if code is None:
        code = ctx.config.inventory.default_warehouse
        if code is None:
            codes = list(
                ctx.session.execute(select(Warehouse.code).where(Warehouse.is_active.is_(True)).limit(2)).scalars()
            )
            if len(codes) != 1:
                raise InvalidInput("say which warehouse: this company has no default warehouse")
            code = codes[0]
    wh = ctx.session.execute(select(Warehouse).where(Warehouse.code == code)).scalar_one_or_none()
    if wh is None:
        raise InvalidInput(f"no warehouse with code {code}")
    if active and not wh.is_active:
        raise InvalidState(f"warehouse {code} is closed")
    return wh


def item_by_ref(ctx: Ctx, item_id: uuid.UUID | None, sku: str | None) -> Item:
    if item_id is not None:
        it = ctx.session.get(Item, item_id)
    else:
        it = ctx.session.execute(select(Item).where(Item.sku == sku)).scalar_one_or_none()
    if it is None:
        raise InvalidInput(f"item {sku or item_id} not found")
    return it


def batch(ctx: Ctx, item: Item, number: str) -> Batch | None:
    return ctx.session.execute(
        select(Batch).where(Batch.item_id == item.id, Batch.number == number)
    ).scalar_one_or_none()


def ensure_batch(ctx: Ctx, item: Item, number: str, *, on: date, mfg: date | None, expiry: date | None) -> Batch:
    b = batch(ctx, item, number)
    if b is not None:
        if expiry is not None and b.expiry_date is not None and expiry != b.expiry_date:
            raise InvalidInput(
                f"batch {number} of {item.sku} already expires on {b.expiry_date.isoformat()}, not {expiry.isoformat()}"
            )
        return b
    if expiry is None and item.shelf_life_days:
        from datetime import timedelta

        expiry = (mfg or on) + timedelta(days=item.shelf_life_days)
    b = Batch(tenant_id=ctx.tenant_id, item_id=item.id, number=number, mfg_date=mfg, expiry_date=expiry)
    ctx.session.add(b)
    ctx.session.flush()
    return b


def bin_for(ctx: Ctx, item: Item, wh: Warehouse, *, lock: bool = True) -> StockBin:
    q = select(StockBin).where(StockBin.item_id == item.id, StockBin.warehouse_id == wh.id)
    if lock:
        q = q.with_for_update()
    b = ctx.session.execute(q).scalar_one_or_none()
    if b is None and not lock:  # a read: an item that never moved here has nothing, no row needed
        return StockBin(item_id=item.id, warehouse_id=wh.id, qty=Z, value=Z)
    if b is None:
        b = StockBin(tenant_id=ctx.tenant_id, item_id=item.id, warehouse_id=wh.id, qty=Z, value=Z)
        ctx.session.add(b)
        ctx.session.flush()
        if lock:  # a concurrent first move would have hit the unique key; lock the row we made
            ctx.session.execute(select(StockBin).where(StockBin.id == b.id).with_for_update())
    return b


def _in_order(item: Item, wh: Warehouse, b: StockBin, on: date) -> None:
    if b.last_date is not None and on < b.last_date:
        raise InvalidState(
            f"{item.sku} in {wh.code} already moved on {b.last_date.isoformat()}; stock is posted in date order, "
            f"so date this {b.last_date.isoformat()} or later"
        )


def _record(
    ctx: Ctx,
    *,
    on: date,
    item: Item,
    wh: Warehouse,
    b: StockBin,
    batch_id: uuid.UUID | None,
    qty: Decimal,
    value: Decimal,
    src: Source,
    reverses: uuid.UUID | None = None,
    stock_type: str = "unrestricted",
) -> StockMove:
    b.qty += qty
    b.value += value
    if b.qty == 0 and b.value != 0:  # cannot happen through issue(); guard the invariant anyway
        raise InvalidState(f"{item.sku} in {wh.code} would be empty but still carry value {b.value}")
    mv = StockMove(
        tenant_id=ctx.tenant_id,
        date=on,
        item_id=item.id,
        warehouse_id=wh.id,
        batch_id=batch_id,
        qty=qty,
        rate=unit(abs(value) / abs(qty)),
        value=value,
        balance_qty=b.qty,
        balance_value=b.value,
        source_type=src.type,
        source_id=src.id,
        source_line_id=src.line_id,
        reverses_id=reverses,
        stock_type=stock_type,
        created_by=ctx.actor.key,
        created_at=ctx.now,
    )
    ctx.session.add(mv)
    ctx.session.flush()
    ctx.session.refresh(mv, ["seq"])
    b.last_date = on
    b.last_seq = mv.seq
    return mv


# ------------------------------------------------------------------ moves


def receive(
    ctx: Ctx,
    *,
    on: date,
    item: Item,
    wh: Warehouse,
    qty: Decimal,
    rate: Decimal,
    src: Source,
    batch_id: uuid.UUID | None = None,
    value: Decimal | None = None,
    lot_date: date | None = None,
    reverses: uuid.UUID | None = None,
    stock_type: str = "unrestricted",
) -> StockMove:
    """Bring ``qty`` into ``wh`` at unit cost ``rate`` (or exactly ``value``). Opens a new lot,
    free to use unless ``stock_type`` puts it in quality inspection or blocks it."""
    if qty <= 0:
        raise InvalidInput("a receipt quantity must be positive")
    if item.has_batch and batch_id is None:
        raise InvalidInput(f"{item.sku} is tracked by batch; give a batch number")
    gl.check_open(ctx, on)
    b = bin_for(ctx, item, wh)
    _in_order(item, wh, b, on)
    val = money(qty * rate) if value is None else value
    mv = _record(
        ctx,
        on=on,
        item=item,
        wh=wh,
        b=b,
        batch_id=batch_id,
        qty=qty,
        value=val,
        src=src,
        reverses=reverses,
        stock_type=stock_type,
    )
    ctx.session.add(
        StockLot(
            tenant_id=ctx.tenant_id,
            item_id=item.id,
            warehouse_id=wh.id,
            batch_id=batch_id,
            date=lot_date or on,
            rate=unit(val / qty),
            qty_in=qty,
            qty_left=qty,
            move_id=mv.id,
            stock_type=stock_type,
        )
    )
    ctx.session.flush()
    return mv


def _lots(
    ctx: Ctx,
    item: Item,
    wh: Warehouse,
    batch_id: uuid.UUID | None,
    types: tuple[str, ...] = ("unrestricted",),
    from_move: uuid.UUID | None = None,
) -> list[tuple[StockLot, Batch | None]]:
    """Lots to pick from, in the order of ``types`` and then earliest expiry, oldest first.
    ``from_move`` keeps to the lots of one receipt (the stock an inspection rejected)."""
    rank = case({t: i for i, t in enumerate(types)}, value=StockLot.stock_type, else_=len(types))
    q = (
        select(StockLot, Batch)
        .outerjoin(Batch, Batch.id == StockLot.batch_id)
        .join(StockMove, StockMove.id == StockLot.move_id)
        .where(
            StockLot.item_id == item.id,
            StockLot.warehouse_id == wh.id,
            StockLot.qty_left > 0,
            StockLot.stock_type.in_(types),
        )
        .order_by(rank, Batch.expiry_date.asc().nulls_last(), StockLot.date, StockMove.seq)
        .with_for_update(of=StockLot)
    )
    if batch_id is not None:
        q = q.where(StockLot.batch_id == batch_id)
    if from_move is not None:
        q = q.where(StockLot.move_id == from_move)
    return [(lot, bt) for lot, bt in ctx.session.execute(q).all()]


def available(ctx: Ctx, item: Item, wh: Warehouse, *, on: date | None = None) -> Decimal:
    """What can be picked now: free stock on hand, less batches past their expiry."""
    on = on or ctx.today
    total = Z
    for lot, bt in _lots_readonly(ctx, item, wh):
        if bt is not None and bt.expiry_date is not None and bt.expiry_date < on:
            continue
        total += lot.qty_left
    return total


def _lots_readonly(ctx: Ctx, item: Item, wh: Warehouse) -> list[tuple[StockLot, Batch | None]]:
    q = (
        select(StockLot, Batch)
        .outerjoin(Batch, Batch.id == StockLot.batch_id)
        .where(
            StockLot.item_id == item.id,
            StockLot.warehouse_id == wh.id,
            StockLot.qty_left > 0,
            StockLot.stock_type == "unrestricted",
        )
    )
    return [(lot, bt) for lot, bt in ctx.session.execute(q).all()]


def held(ctx: Ctx, item: Item, wh: Warehouse) -> dict[str, Decimal]:
    """Stock of ``item`` in ``wh`` that is not free to use, by stock type."""
    rows = ctx.session.execute(
        select(StockLot.stock_type, func.sum(StockLot.qty_left))
        .where(
            StockLot.item_id == item.id,
            StockLot.warehouse_id == wh.id,
            StockLot.qty_left > 0,
            StockLot.stock_type != "unrestricted",
        )
        .group_by(StockLot.stock_type)
    ).all()
    return {t: q for t, q in rows}


def issue(
    ctx: Ctx,
    *,
    on: date,
    item: Item,
    wh: Warehouse,
    qty: Decimal,
    src: Source,
    batch_id: uuid.UUID | None = None,
    allow_expired: bool = False,
    types: tuple[str, ...] = ("unrestricted",),
    from_move: uuid.UUID | None = None,
) -> list[StockMove]:
    """Take ``qty`` out of ``wh``: one move per batch and stock type used, valued by the
    company's method. Only free stock is picked unless ``types`` names others, in the order
    to take them (a return to the supplier takes rejected stock first)."""
    if qty <= 0:
        raise InvalidInput("an issue quantity must be positive")
    gl.check_open(ctx, on)
    b = bin_for(ctx, item, wh)
    _in_order(item, wh, b, on)
    if b.qty < qty:
        raise InvalidState(f"only {fmt_qty(b.qty)} {item.uom} of {item.sku} in {wh.code}; {fmt_qty(qty)} needed")
    lots = _lots(ctx, item, wh, batch_id, types, from_move)
    picks: OrderedDict[tuple[uuid.UUID | None, str], list[tuple[StockLot, Decimal]]] = OrderedDict()
    need = qty
    expired_skipped = Z
    for lot, bt in lots:
        if need == 0:
            break
        if bt is not None and bt.expiry_date is not None and bt.expiry_date < on and not allow_expired:
            if batch_id is not None:
                raise InvalidState(
                    f"batch {bt.number} of {item.sku} expired on {bt.expiry_date.isoformat()}; "
                    "it can only leave through a write-off"
                )
            expired_skipped += lot.qty_left
            continue
        take = min(lot.qty_left, need)
        picks.setdefault((lot.batch_id, lot.stock_type), []).append((lot, take))
        need -= take
    if need > 0:
        bt_row = ctx.session.get(Batch, batch_id) if batch_id else None
        where = f"batch {bt_row.number} in {wh.code}" if bt_row else wh.code
        notes = [f"{fmt_qty(expired_skipped)} more is past its expiry"] if expired_skipped else []
        for t, q in held(ctx, item, wh).items():
            if t not in types and q > 0:
                notes.append(f"{fmt_qty(q)} is {TYPE_LABEL[t]}")
        extra = f" ({'; '.join(notes)})" if notes else ""
        raise InvalidState(
            f"only {fmt_qty(qty - need)} {item.uom} of {item.sku} can be picked from {where}{extra}; "
            f"{fmt_qty(qty)} needed"
        )
    fifo = ctx.config.inventory.valuation == "fifo"
    avg = b.value / b.qty
    moves: list[StockMove] = []
    remaining_qty = b.qty - qty
    chunks = list(picks.items())
    for i, ((bid, stype), takes) in enumerate(chunks):
        q = sum((t for _, t in takes), Z)
        val = money(sum((lot.rate * t for lot, t in takes), Z)) if fifo else money(avg * q)
        if i == len(chunks) - 1 and remaining_qty == 0:
            val = b.value  # the bin empties: take its whole value, no stray paise
        elif val > b.value:
            val = b.value
        for lot, t in takes:
            lot.qty_left -= t
        moves.append(
            _record(ctx, on=on, item=item, wh=wh, b=b, batch_id=bid, qty=-q, value=-val, src=src, stock_type=stype)
        )
    ctx.session.flush()
    return moves


def _value_move(
    ctx: Ctx,
    *,
    on: date,
    item: Item,
    wh: Warehouse,
    b: StockBin,
    lot: StockLot,
    value: Decimal,
    src: Source,
    reverses: uuid.UUID | None = None,
) -> StockMove:
    b.value += value
    mv = StockMove(
        tenant_id=ctx.tenant_id,
        date=on,
        item_id=item.id,
        warehouse_id=wh.id,
        batch_id=lot.batch_id,
        qty=Z,
        rate=Z,
        value=value,
        balance_qty=b.qty,
        balance_value=b.value,
        source_type=src.type,
        source_id=src.id,
        source_line_id=src.line_id,
        reverses_id=reverses,
        created_by=ctx.actor.key,
        created_at=ctx.now,
    )
    ctx.session.add(mv)
    ctx.session.flush()
    ctx.session.refresh(mv, ["seq"])
    b.last_date = on
    b.last_seq = mv.seq
    return mv


def revalue(
    ctx: Ctx, *, on: date, item: Item, wh: Warehouse, parts: list[tuple[StockLot, Decimal]], src: Source
) -> list[dict[str, str]]:
    """Add cost to stock still on hand (a landed cost billed after the goods arrived). No
    quantity moves: each lot's value, and so its unit cost, goes up. Returns what was done, so
    it can be undone exactly while nothing else has moved."""
    gl.check_open(ctx, on)
    b = bin_for(ctx, item, wh)
    _in_order(item, wh, b, on)
    done: list[dict[str, str]] = []
    for lot, value in parts:
        if value <= 0 or lot.qty_left <= 0:
            continue
        old = lot.rate
        lot.rate = unit((lot.rate * lot.qty_left + value) / lot.qty_left)
        mv = _value_move(ctx, on=on, item=item, wh=wh, b=b, lot=lot, value=value, src=src)
        done.append(
            {
                "move_id": str(mv.id),
                "lot_id": str(lot.id),
                "item_id": str(item.id),
                "warehouse_id": str(wh.id),
                "old_rate": str(old),
                "qty_left": str(lot.qty_left),
                "value": str(value),
            }
        )
    ctx.session.flush()
    return done


def unrevalue(ctx: Ctx, done: list[dict[str, str]], *, on: date, src: Source) -> None:
    """Undo ``revalue``: allowed only while nothing else has moved those items in those warehouses."""
    gl.check_open(ctx, on)
    mine = {uuid.UUID(d["move_id"]) for d in done}
    plan: list[tuple[dict[str, str], Item, Warehouse, StockBin, StockLot]] = []
    for d in done:
        item = ctx.session.get(Item, uuid.UUID(d["item_id"]))
        wh = ctx.session.get(Warehouse, uuid.UUID(d["warehouse_id"]))
        assert item is not None and wh is not None
        b = bin_for(ctx, item, wh)
        last = ctx.session.execute(select(StockMove.id).where(StockMove.seq == b.last_seq)).scalar_one_or_none()
        lot = ctx.session.execute(
            select(StockLot).where(StockLot.id == uuid.UUID(d["lot_id"])).with_for_update()
        ).scalar_one()
        if last not in mine or lot.qty_left != Decimal(d["qty_left"]):
            raise InvalidState(
                f"{item.sku} in {wh.code} has moved since the landed cost was added; post a correcting entry instead"
            )
        _in_order(item, wh, b, on)
        plan.append((d, item, wh, b, lot))
    for d, item, wh, b, lot in reversed(plan):
        lot.rate = Decimal(d["old_rate"])
        _value_move(
            ctx,
            on=on,
            item=item,
            wh=wh,
            b=b,
            lot=lot,
            value=-Decimal(d["value"]),
            src=src,
            reverses=uuid.UUID(d["move_id"]),
        )
    ctx.session.flush()


def reverse_source(ctx: Ctx, src_type: str, src_id: uuid.UUID, *, on: date) -> list[StockMove]:
    """Undo every move of one document, newest first. Allowed only while nothing else has
    moved the same items in the same warehouses since, so costs stay exactly as posted."""
    moves = list(
        ctx.session.execute(
            select(StockMove)
            .where(StockMove.source_type == src_type, StockMove.source_id == src_id, StockMove.reverses_id.is_(None))
            .order_by(StockMove.seq.desc())
        ).scalars()
    )
    if not moves:
        return []
    already = ctx.session.execute(
        select(StockMove.id).where(StockMove.reverses_id.in_([m.id for m in moves])).limit(1)
    ).first()
    if already:
        raise InvalidState("these stock moves are already reversed")
    seqs = {m.seq for m in moves}
    cache: dict[tuple[uuid.UUID, uuid.UUID], tuple[Item, Warehouse, StockBin]] = {}
    for m in moves:
        key = (m.item_id, m.warehouse_id)
        if key not in cache:
            it, wh = ctx.session.get(Item, m.item_id), ctx.session.get(Warehouse, m.warehouse_id)
            assert it is not None and wh is not None
            b = bin_for(ctx, it, wh)
            if b.last_seq not in seqs:
                raise InvalidState(
                    f"{it.sku} in {wh.code} has moved since; post a correcting entry instead of cancelling this one"
                )
            _in_order(it, wh, b, on)
            cache[key] = (it, wh, b)
    gl.check_open(ctx, on)
    out: list[StockMove] = []
    src = Source(src_type, src_id)
    for m in moves:
        it, wh, b = cache[(m.item_id, m.warehouse_id)]
        if m.qty > 0:  # undo a receipt: its lots (one, or two once an inspection split it) must be untouched
            lots = list(
                ctx.session.execute(select(StockLot).where(StockLot.move_id == m.id).with_for_update()).scalars()
            )
            if sum((lot.qty_left for lot in lots), Z) != m.qty:
                raise InvalidState(f"some of {it.sku} from this entry has already left {wh.code}")
            for lot in lots:
                lot.qty_left = Z
            out.append(
                _record(
                    ctx,
                    on=on,
                    item=it,
                    wh=wh,
                    b=b,
                    batch_id=m.batch_id,
                    qty=-m.qty,
                    value=-m.value,
                    src=src,
                    reverses=m.id,
                    stock_type=m.stock_type,
                )
            )
        else:  # undo an issue: the goods come back as a lot at the cost they left at, as they were
            mv = _record(
                ctx,
                on=on,
                item=it,
                wh=wh,
                b=b,
                batch_id=m.batch_id,
                qty=-m.qty,
                value=-m.value,
                src=src,
                reverses=m.id,
                stock_type=m.stock_type,
            )
            ctx.session.add(
                StockLot(
                    tenant_id=ctx.tenant_id,
                    item_id=it.id,
                    warehouse_id=wh.id,
                    batch_id=m.batch_id,
                    date=m.date,
                    rate=m.rate,
                    qty_in=-m.qty,
                    qty_left=-m.qty,
                    move_id=mv.id,
                    stock_type=m.stock_type,
                )
            )
            out.append(mv)
    ctx.session.flush()
    return out


def estimate_issue(ctx: Ctx, item: Item, wh: Warehouse, qty: Decimal) -> Decimal:
    """What taking ``qty`` out would cost now, without moving anything (for approval rules)."""
    b = bin_for(ctx, item, wh, lock=False)
    if b.qty <= 0:
        return Z
    if ctx.config.inventory.valuation == "fifo":
        need, val = qty, Z
        for lot, _ in _lots_readonly(ctx, item, wh):
            take = min(lot.qty_left, need)
            val += lot.rate * take
            need -= take
            if need == 0:
                break
        return money(val)
    return money(b.value / b.qty * min(qty, b.qty))


def avg_cost(ctx: Ctx, item: Item, wh: Warehouse) -> Decimal | None:
    b = bin_for(ctx, item, wh, lock=False)
    return unit(b.value / b.qty) if b.qty > 0 else None


def last_cost(ctx: Ctx, item: Item) -> Decimal | None:
    """The unit cost of the item's latest receipt in any warehouse (to value stock found where
    the item has none)."""
    return ctx.session.execute(
        select(StockMove.rate)
        .where(StockMove.item_id == item.id, StockMove.qty > 0, StockMove.reverses_id.is_(None))
        .order_by(StockMove.seq.desc())
        .limit(1)
    ).scalar_one_or_none()


def batch_qty(ctx: Ctx, item: Item, wh: Warehouse, batch_id: uuid.UUID) -> Decimal:
    return sum(
        (lot.qty_left for lot, _ in _lots_readonly(ctx, item, wh) if lot.batch_id == batch_id),
        Z,
    )


def seed_warehouses(ctx: Ctx) -> int:
    """Create the warehouses the pack lists (provisioning)."""
    if not enabled(ctx):
        return 0
    have = set(ctx.session.execute(select(Warehouse.code)).scalars())
    n = 0
    for w in ctx.config.inventory.warehouses:
        if w.code not in have:
            ctx.session.add(Warehouse(tenant_id=ctx.tenant_id, code=w.code, name=w.name, address=w.address))
            n += 1
    ctx.session.flush()
    return n


def post_cost(
    ctx: Ctx, *, on: date, memo: str, debit: str, credit: str, amount: Decimal, source_type: str, source_id: str
) -> uuid.UUID | None:
    """Post a two-line cost entry using mapped account keys; returns the entry id (None for zero)."""
    if amount == 0:
        return None
    m = ctx.config.coa.mapping
    if amount < 0:
        debit, credit, amount = credit, debit, -amount
    je = gl.post(
        ctx,
        on=on,
        memo=memo,
        lines=[gl.Line(m[debit], debit=amount), gl.Line(m[credit], credit=amount)],
        source_type=source_type,
        source_id=source_id,
    )
    return je.id


def write_off_account(ctx: Ctx) -> str:
    """The account for stock written off: its own where the chart maps one (adding it for
    companies set up before it existed), otherwise stock adjustments."""
    m = ctx.config.coa.mapping
    code = m.get("stock_write_off")
    if code is None:
        return m["stock_adjustment"]
    if ctx.session.execute(select(Account.id).where(Account.code == code)).first() is None:
        gl.seed_accounts(ctx, ctx.config)
    return code


def adjustment_lines(ctx: Ctx, *, gains: Decimal, losses: Decimal) -> list[gl.Line]:
    """Ledger lines for an adjustment whose losses are written off: losses to stock written
    off, any gains to stock adjustments, the net to inventory."""
    m = ctx.config.coa.mapping
    lines = [gl.Line(write_off_account(ctx), debit=losses)]
    if gains:
        lines.append(gl.Line(m["stock_adjustment"], credit=gains))
    net = gains - losses
    if net:
        lines.append(gl.Line(m["inventory"], debit=net) if net > 0 else gl.Line(m["inventory"], credit=-net))
    return lines


def ship(
    ctx: Ctx,
    *,
    on: date,
    wh: Warehouse,
    lines: list[tuple[Any, uuid.UUID, Decimal, str | None]],
    source_type: str,
    source_id: uuid.UUID,
    number: str,
) -> tuple[Decimal, uuid.UUID | None]:
    """Take sold goods out of stock and post their cost (Dr cost of goods sold, Cr inventory).

    ``lines`` holds (document line, item id, qty, batch number); each line's ``cost`` is set
    when it has one. Items that are not stocked are skipped. Returns the total cost and the
    journal entry id.
    """
    if not wh.is_active:
        raise InvalidState(f"warehouse {wh.code} is closed")
    total = Z
    for doc_line, item_id, qty, batch_no in lines:
        it = ctx.session.get(Item, item_id)
        assert it is not None
        if not it.is_stock_item:
            continue
        bid = None
        if batch_no:
            bt = batch(ctx, it, batch_no)
            if bt is None:
                raise InvalidInput(f"{it.sku} has no batch {batch_no}")
            bid = bt.id
        moves = issue(
            ctx, on=on, item=it, wh=wh, qty=qty, src=Source(source_type, source_id, doc_line.id), batch_id=bid
        )
        cost = -sum((m.value for m in moves), Z)
        if hasattr(doc_line, "cost"):
            doc_line.cost = cost
        total += cost
    je = post_cost(
        ctx,
        on=on,
        memo=f"Cost of goods shipped on {number}",
        debit="cogs",
        credit="inventory",
        amount=total,
        source_type=f"{source_type}_cost",
        source_id=str(source_id),
    )
    return total, je


def ship_delivery(ctx: Ctx, dn: Any) -> Decimal:
    """A delivery note leaves the warehouse it was raised against."""
    wh = ctx.session.get(Warehouse, dn.warehouse_id) if dn.warehouse_id else warehouse(ctx, None)
    if wh is None:
        raise InvalidInput("the delivery's warehouse no longer exists")
    dn.warehouse_id = wh.id
    total, dn.journal_entry_id = ship(
        ctx,
        on=dn.date,
        wh=wh,
        lines=[(dl, dl.item_id, dl.qty, dl.batch_no) for dl in dn.lines],
        source_type="delivery",
        source_id=dn.id,
        number=dn.number,
    )
    return total


def ship_invoice(ctx: Ctx, inv: Any) -> Decimal:
    """An invoice raised without a sales order is also the delivery: goods leave the default warehouse."""
    total, _ = ship(
        ctx,
        on=inv.date,
        wh=warehouse(ctx, None),
        lines=[(il, il.item_id, il.qty, None) for il in inv.lines if il.item_id is not None],
        source_type="invoice",
        source_id=inv.id,
        number=inv.number,
    )
    return total


def unship_invoice(ctx: Ctx, inv: Any, *, on: date) -> None:
    """Bring a cancelled direct invoice's goods back and reverse their cost."""
    from ..ledger.models import JournalEntry

    reverse_source(ctx, "invoice", inv.id, on=on)
    je = ctx.session.execute(
        select(JournalEntry).where(
            JournalEntry.source_type == "invoice_cost",
            JournalEntry.source_id == str(inv.id),
            JournalEntry.reverses_id.is_(None),
        )
    ).scalar_one_or_none()
    if je is not None:
        gl.reverse(ctx, je.id, on=on, memo=f"Goods back from cancelled invoice {inv.number}")
