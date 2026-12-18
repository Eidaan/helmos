"""Manufacturing helpers: BOM lookups and explosion, work centres and routings, cost roll-up,
and material needs."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from decimal import ROUND_UP, Decimal
from typing import Any

from sqlalchemy import func, select

from ...kernel.config import CompanyConfig
from ...kernel.context import Ctx
from ...kernel.errors import InvalidInput, InvalidState, NotFound
from ..inv import service as st
from ..inv.models import StockBin, Warehouse
from ..o2c.models import Item
from .models import Bom, BomOperation, WorkCentre, WorkOrder

Z = Decimal("0")
MILLI = Decimal("0.001")
SIXTY = Decimal("60")
HUNDRED = Decimal("100")
OPEN = ("draft", "released", "in_progress")  # work orders that will still make something


def qty3(v: Decimal) -> Decimal:
    """Quantities needed are rounded up to three places, so a part is never short by a rounding."""
    return v.quantize(MILLI, rounding=ROUND_UP)


def enabled(ctx: Ctx) -> bool:
    return ctx.config.manufacturing.enabled and ctx.config.inventory.enabled


def require_enabled(ctx: Ctx) -> None:
    if not enabled(ctx):
        raise InvalidState("manufacturing is not switched on for this company")


# ------------------------------------------------------------------ work centres


def seed_work_centres(ctx: Ctx, config: CompanyConfig) -> int:
    """Create the pack's work centres that the company does not have yet."""
    if not config.manufacturing.enabled:
        return 0
    from ..ledger.models import CostCentre

    have = set(ctx.session.execute(select(WorkCentre.code)).scalars())
    centres = set(ctx.session.execute(select(CostCentre.code)).scalars()) if config.controlling.enabled else set()
    n = 0
    for w in config.manufacturing.work_centres:
        if w.code in have:
            continue
        ctx.session.add(
            WorkCentre(
                tenant_id=ctx.tenant_id,
                code=w.code,
                name=w.name,
                cost_centre=w.cost_centre if w.cost_centre in centres else None,
                hours_per_day=w.hours_per_day,
                days_per_week=w.days_per_week,
                labour_rate=w.labour_rate,
                overhead_rate=w.overhead_rate,
                created_at=ctx.now,
            )
        )
        n += 1
    ctx.session.flush()
    return n


def ensure_work_centres(ctx: Ctx) -> None:
    """Companies that switched manufacturing on before routings existed get the pack's centres."""
    if enabled(ctx) and not ctx.session.execute(select(WorkCentre.id).limit(1)).first():
        seed_work_centres(ctx, ctx.config)


def work_centre(ctx: Ctx, code: str) -> WorkCentre:
    ensure_work_centres(ctx)
    wc = ctx.session.execute(select(WorkCentre).where(WorkCentre.code == code)).scalar_one_or_none()
    if wc is None:
        raise NotFound(f"work centre {code} not found")
    return wc


def hours(minutes: Decimal) -> Decimal:
    return (minutes / SIXTY).quantize(MILLI)


def op_hours(op: BomOperation, qty: Decimal) -> tuple[Decimal, Decimal]:
    """Standard setup and run hours for making ``qty`` with one routing step."""
    return hours(op.setup_minutes), hours(op.run_minutes * qty)


def conversion_for(ctx: Ctx, b: Bom, qty: Decimal) -> Decimal:
    """Standard labour and overhead for ``qty``: from the routing's hours, else the flat cost."""
    if not b.operations:
        return st.money(b.conversion_cost * qty / b.output_qty)
    total = Z
    for op in b.operations:
        wc = ctx.session.get(WorkCentre, op.work_centre_id)
        assert wc is not None
        setup, run = op_hours(op, qty)
        total += (setup + run) * wc.rate
    return st.money(total)


def bom(ctx: Ctx, code: str) -> Bom:
    b = ctx.session.execute(select(Bom).where(Bom.code == code)).scalar_one_or_none()
    if b is None:
        raise NotFound(f"BOM {code} not found")
    return b


def default_bom(ctx: Ctx, item_id: uuid.UUID) -> Bom | None:
    return ctx.session.execute(
        select(Bom).where(Bom.item_id == item_id, Bom.is_default.is_(True), Bom.is_active.is_(True))
    ).scalar_one_or_none()


def bom_for(ctx: Ctx, item: Item, code: str | None) -> Bom:
    if code:
        b = bom(ctx, code)
        if b.item_id != item.id:
            raise InvalidInput(f"BOM {code} makes another item, not {item.sku}")
        if not b.is_active:
            raise InvalidState(f"BOM {code} is no longer active")
        return b
    b = default_bom(ctx, item.id)
    if b is None:
        raise InvalidState(f"{item.sku} has no default bill of materials; create one or name a BOM")
    return b


def needs(b: Bom, qty: Decimal) -> list[tuple[uuid.UUID, Decimal]]:
    """Component quantities to make ``qty`` of the BOM's item, scrap included."""
    out = []
    for ln in b.lines:
        q = ln.qty * qty / b.output_qty * (1 + ln.scrap_pct / HUNDRED)
        out.append((ln.item_id, qty3(q)))
    return out


def check_no_cycle(ctx: Ctx, item_id: uuid.UUID, components: list[uuid.UUID]) -> None:
    """Refuse a BOM whose components (through their own default BOMs) lead back to the item."""
    seen: set[uuid.UUID] = set()
    stack = list(components)
    while stack:
        cur = stack.pop()
        if cur == item_id:
            it = ctx.session.get(Item, item_id)
            raise InvalidInput(f"{it.sku if it else item_id} would end up inside its own bill of materials")
        if cur in seen:
            continue
        seen.add(cur)
        sub = default_bom(ctx, cur)
        if sub is not None:
            stack.extend(ln.item_id for ln in sub.lines)


def on_hand(ctx: Ctx, item_id: uuid.UUID, wh: Warehouse | None = None) -> tuple[Decimal, Decimal]:
    """Quantity and value of an item in one warehouse, or across all of them."""
    q = select(func.coalesce(func.sum(StockBin.qty), 0), func.coalesce(func.sum(StockBin.value), 0)).where(
        StockBin.item_id == item_id
    )
    if wh is not None:
        q = q.where(StockBin.warehouse_id == wh.id)
    qty, value = ctx.session.execute(q).one()
    return Decimal(qty), Decimal(value)


def unit_cost(ctx: Ctx, item: Item) -> tuple[Decimal | None, str]:
    """What one unit costs today: its average cost in stock, else its default BOM rolled up."""
    qty, value = on_hand(ctx, item.id)
    if qty > 0:
        return st.unit(value / qty), "stock"
    b = default_bom(ctx, item.id)
    if b is not None:
        roll = roll_up(ctx, b)
        return roll.unit_cost, "bom"
    return None, "none"


@dataclass
class CostLine:
    sku: str
    name: str
    qty: Decimal
    unit_cost: Decimal | None
    cost: Decimal | None
    source: str  # stock | bom | none
    children: list[CostLine] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "sku": self.sku,
            "name": self.name,
            "qty": self.qty,
            "unit_cost": self.unit_cost,
            "cost": self.cost,
            "source": self.source,
            "children": [c.to_dict() for c in self.children],
        }


@dataclass
class RollUp:
    material: Decimal
    conversion: Decimal
    unit_cost: Decimal | None
    lines: list[CostLine]
    missing: list[str]  # components with no cost: never in stock and no BOM


def roll_up(ctx: Ctx, b: Bom, depth: int = 0) -> RollUp:
    """Cost of one unit of the BOM's item: components at today's cost plus conversion, per unit."""
    if depth > 8:
        raise InvalidState("bills of materials are nested more than eight levels deep")
    lines: list[CostLine] = []
    missing: list[str] = []
    material = Z
    for comp_id, q in needs(b, b.output_qty):
        it = ctx.session.get(Item, comp_id)
        assert it is not None
        qty_stock, val_stock = on_hand(ctx, it.id)
        children: list[CostLine] = []
        if qty_stock > 0:
            uc: Decimal | None = st.unit(val_stock / qty_stock)
            source = "stock"
        else:
            sub = default_bom(ctx, it.id)
            if sub is not None:
                r = roll_up(ctx, sub, depth + 1)
                uc, source, children = r.unit_cost, "bom", r.lines
                missing.extend(r.missing)
            else:
                uc, source = None, "none"
                missing.append(it.sku)
        cost = st.money(uc * q) if uc is not None else None
        material += cost or Z
        lines.append(CostLine(it.sku, it.name, q, uc, cost, source, children))
    conversion = conversion_for(ctx, b, b.output_qty)
    per_unit = (material + conversion) / b.output_qty
    return RollUp(
        material=st.money(material / b.output_qty),
        conversion=st.money(conversion / b.output_qty),
        unit_cost=None if missing else st.unit(per_unit),
        lines=lines,
        missing=sorted(set(missing)),
    )


def open_wo_qty(ctx: Ctx, item_id: uuid.UUID) -> Decimal:
    """What open work orders will still make of an item."""
    v = ctx.session.execute(
        select(func.coalesce(func.sum(WorkOrder.qty - WorkOrder.qty_done), 0)).where(
            WorkOrder.item_id == item_id, WorkOrder.status.in_(OPEN)
        )
    ).scalar_one()
    return Decimal(v)


def warehouse_or_default(ctx: Ctx, code: str | None, which: str) -> Warehouse:
    m = ctx.config.manufacturing
    fallback = m.materials_warehouse if which == "materials" else m.finished_warehouse
    return st.warehouse(ctx, code or fallback or ctx.config.inventory.default_warehouse)
