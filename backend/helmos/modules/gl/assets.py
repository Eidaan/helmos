"""Fixed asset register: capitalisation, monthly depreciation and disposal.

How the books move:

* A supplier bill for an asset posts its cost to the asset clearing account (assets awaiting
  capitalisation), never straight to the asset accounts, which only this register posts to.
* Capitalising moves the cost from clearing (or the bank) to the class's asset account.
* The monthly run charges depreciation from the day the asset was put to use, pro rata by day
  in a part month: straight line spreads cost less residual over the useful life; written-down
  value charges the yearly rate on the book value at the start of each month. Book value never
  falls below the residual value. One journal per month: debit depreciation, credit each class's
  accumulated depreciation.
* Disposal charges depreciation up to the day, takes out cost and accumulated depreciation,
  brings in any sale proceeds and books the difference as a gain or a loss.
"""

from __future__ import annotations

import calendar
import uuid
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import func, select

from ...kernel.commands import command
from ...kernel.config import AssetClass
from ...kernel.context import Ctx
from ...kernel.errors import InvalidInput, InvalidState, NotFound
from ...kernel.money import inr
from ...kernel.numbering import next_number
from ..ledger import service as gl
from ..ledger.models import Account
from . import schemas as S
from .commands import controlled
from .models import DepreciationLine, DepreciationRun, FixedAsset

Z = Decimal("0")
CENT = Decimal("0.01")
ASSET = "fixed_asset"
DEPRECIATION = "depreciation"
DISPOSAL = "asset_disposal"


def month_end(d: date) -> date:
    return date(d.year, d.month, calendar.monthrange(d.year, d.month)[1])


def _enabled(ctx: Ctx) -> None:
    if not ctx.config.assets.enabled:
        raise InvalidState("this company does not keep a fixed asset register; switch it on in setup")


def asset_class(ctx: Ctx, code: str) -> AssetClass:
    cls = ctx.config.assets.classes.get(code)
    if cls is None:
        raise InvalidInput(f"unknown asset class {code}; pick one of {sorted(ctx.config.assets.classes)}")
    return cls


def get_asset(ctx: Ctx, asset_id: uuid.UUID) -> FixedAsset:
    a = ctx.session.get(FixedAsset, asset_id)
    if a is None:
        raise NotFound("asset not found")
    return a


# ------------------------------------------------------------------ the calculation


@dataclass
class Charge:
    asset: FixedAsset
    start: date
    end: date
    opening: Decimal  # book value before the charge
    amount: Decimal = Z
    months: list[tuple[date, date, Decimal]] = field(default_factory=list)


def charge(asset: FixedAsset, start: date, end: date, accumulated: Decimal | None = None) -> Charge:
    """Depreciation on ``asset`` for the days ``start`` to ``end``, month by month."""
    acc = asset.accumulated if accumulated is None else accumulated
    out = Charge(asset, start, end, asset.cost - acc)
    cap = asset.cost - asset.residual
    d = start
    while d <= end and acc < cap:
        last = month_end(d)
        seg_end = min(last, end)
        days, in_month = (seg_end - d).days + 1, last.day
        if asset.method == "slm":
            monthly = (asset.cost - asset.residual) / asset.life_months
        else:
            monthly = (asset.cost - acc) * asset.wdv_rate / Decimal(1200)
        amt = (monthly * days / in_month).quantize(CENT, ROUND_HALF_UP)
        amt = min(amt, cap - acc)
        if amt > 0:
            out.months.append((d, seg_end, amt))
            acc += amt
            out.amount += amt
        d = seg_end + timedelta(days=1)
    return out


def _start(asset: FixedAsset) -> date:
    return asset.depreciated_to + timedelta(days=1) if asset.depreciated_to else asset.put_to_use


def last_run(ctx: Ctx) -> date | None:
    return ctx.session.execute(select(func.max(DepreciationRun.period_end))).scalar_one()


def run_charges(ctx: Ctx, period_end: date) -> list[Charge]:
    """What a run up to ``period_end`` would charge, asset by asset. Reads only."""
    assets = ctx.session.execute(
        select(FixedAsset)
        .where(FixedAsset.status == "active", FixedAsset.put_to_use <= period_end)
        .order_by(FixedAsset.number)
    ).scalars()
    out = []
    for a in assets:
        start = _start(a)
        if start > period_end:
            continue
        out.append(charge(a, start, period_end))
    return out


def check_run_date(ctx: Ctx, period_end: date) -> None:
    if period_end != month_end(period_end):
        raise InvalidInput("depreciation runs for whole months; pick the last day of a month")
    if period_end > ctx.today:
        raise InvalidInput("a month can be depreciated only once it has ended")
    last = last_run(ctx)
    if last is not None:
        if period_end <= last:
            raise InvalidState(f"depreciation has already run up to {last.isoformat()}")
        nxt = month_end(last + timedelta(days=1))
        if period_end != nxt:
            raise InvalidState(f"run {nxt:%B %Y} first; depreciation runs one month at a time")


# ------------------------------------------------------------------ register


@command(
    "gl.create_asset",
    stage="commit",
    doc_type="fixed_asset",
    title=lambda ctx, inp: f"New asset: {inp.name} ({inr(inp.cost)})",
)
def create_asset(ctx: Ctx, inp: S.CreateAsset) -> dict[str, Any]:
    """Add an asset to the register as a draft. It depreciates once it is capitalised."""
    from ..p2p.models import PurchaseBill, Supplier  # local: purchasing posts to the ledger, not the other way

    _enabled(ctx)
    cls = asset_class(ctx, inp.class_code)
    method = inp.method or cls.method
    rate = inp.wdv_rate if inp.wdv_rate is not None else cls.wdv_rate
    if method == "wdv" and not rate:
        raise InvalidInput("a written-down value asset needs a yearly rate")
    residual = (
        inp.residual
        if inp.residual is not None
        else (inp.cost * cls.residual_pct / Decimal(100)).quantize(CENT, ROUND_HALF_UP)
    )
    if inp.cost_centre:
        depr = ctx.config.coa.mapping["depreciation"]
        gl.check_cost_centres(ctx, [(depr, "expense", inp.cost_centre)])
    supplier = inp.supplier
    if inp.bill_id is not None:
        bill = ctx.session.get(PurchaseBill, inp.bill_id)
        if bill is None:
            raise NotFound("supplier bill not found")
        if bill.status in ("draft", "cancelled"):
            raise InvalidState(f"bill {bill.number} is {bill.status}; post it first")
        if not supplier:
            s = ctx.session.get(Supplier, bill.supplier_id)
            supplier = s.name if s else ""
    a = FixedAsset(
        tenant_id=ctx.tenant_id,
        number=next_number(ctx, "fixed_asset", inp.put_to_use),
        name=inp.name,
        class_code=inp.class_code,
        status="draft",
        location=inp.location,
        serial_no=inp.serial_no,
        custodian=inp.custodian,
        cost_centre=inp.cost_centre,
        supplier=supplier[:200],
        bill_id=inp.bill_id,
        cost=inp.cost,
        residual=residual,
        method=method,
        life_months=inp.life_months or cls.life_years * 12,
        wdv_rate=rate if method == "wdv" else Z,
        put_to_use=inp.put_to_use,
        notes=inp.notes,
        created_by=ctx.actor.key,
        created_at=ctx.now,
    )
    ctx.session.add(a)
    ctx.session.flush()
    return {"id": str(a.id), "number": a.number, "status": a.status, "residual": str(residual)}


def _cap_vars(ctx: Ctx, inp: S.CapitaliseAsset) -> dict[str, Any]:
    a = ctx.session.get(FixedAsset, inp.asset_id)
    return {"amount": a.cost if a else Z}


def _cap_title(ctx: Ctx, inp: S.CapitaliseAsset) -> str:
    a = ctx.session.get(FixedAsset, inp.asset_id)
    return f"Capitalise {a.number} {a.name} ({inr(a.cost)})" if a else "Capitalise an asset"


@command(
    "gl.capitalise_asset",
    stage="commit",
    doc_type="fixed_asset",
    rule_vars=_cap_vars,
    amount=lambda ctx, inp: _cap_vars(ctx, inp)["amount"],
    title=_cap_title,
)
def capitalise_asset(ctx: Ctx, inp: S.CapitaliseAsset) -> dict[str, Any]:
    """Move a draft asset's cost into its asset account so that it starts to depreciate."""
    _enabled(ctx)
    a = get_asset(ctx, inp.asset_id)
    if a.status != "draft":
        raise InvalidState(f"{a.number} is already {a.status}")
    limit = ctx.config.assets.capitalise_above
    if a.cost < limit:
        raise InvalidInput(f"{a.number} costs less than the capitalisation limit of {inr(limit)}; expense it")
    on = inp.date or ctx.today
    if on > ctx.today:
        raise InvalidInput("the capitalisation date cannot be in the future")
    if a.put_to_use > ctx.today:
        raise InvalidInput("an asset is capitalised once it is put to use")
    cls = asset_class(ctx, a.class_code)
    m = ctx.config.coa.mapping
    credit = inp.credit_account or m["asset_clearing"]
    acc = ctx.session.execute(select(Account).where(Account.code == credit)).scalar_one_or_none()
    if acc is None or not acc.is_active:
        raise InvalidInput(f"account {credit} not found")
    if credit in controlled(ctx) or acc.type not in ("asset", "liability", "equity"):
        raise InvalidInput(f"capitalise from the clearing account, a bank account or a loan, not {credit} {acc.name}")
    if credit == m.get("asset_clearing"):
        waiting = gl.balances(ctx, end=on, codes=[credit]).get(credit, Z)
        if waiting < a.cost:
            raise InvalidState(
                f"only {inr(max(waiting, Z))} is waiting in {credit} {acc.name} on {on:%d %b %Y}; "
                "post the supplier bill to it first, or capitalise from the bank"
            )
    je = gl.post(
        ctx,
        on=on,
        memo=f"Capitalised {a.number} {a.name}",
        lines=[
            gl.Line(cls.asset_account, debit=a.cost, note=a.name[:200]),
            gl.Line(credit, credit=a.cost, note=a.number),
        ],
        source_type=ASSET,
        source_id=str(a.id),
    )
    a.status, a.capitalised_on, a.credit_account, a.capitalise_entry_id = "active", on, credit, je.id
    ctx.session.flush()
    return {"id": str(a.id), "number": a.number, "journal": je.number, "cost": str(a.cost)}


# ------------------------------------------------------------------ depreciation run


def _run_vars(ctx: Ctx, inp: S.RunDepreciation) -> dict[str, Any]:
    return {"amount": sum((c.amount for c in run_charges(ctx, inp.period_end)), Z)}


@command(
    "gl.run_depreciation",
    stage="commit",
    doc_type="depreciation_run",
    rule_vars=_run_vars,
    amount=lambda ctx, inp: _run_vars(ctx, inp)["amount"],
    title=lambda ctx, inp: f"Depreciation for {inp.period_end:%B %Y}",
)
def run_depreciation(ctx: Ctx, inp: S.RunDepreciation) -> dict[str, Any]:
    """Charge one month's depreciation on every asset in use and post it as one journal."""
    _enabled(ctx)
    check_run_date(ctx, inp.period_end)
    gl.check_open(ctx, inp.period_end)
    charges = run_charges(ctx, inp.period_end)
    total = sum((c.amount for c in charges), Z)
    run = DepreciationRun(
        tenant_id=ctx.tenant_id,
        number=next_number(ctx, "depreciation_run", inp.period_end),
        period_end=inp.period_end,
        total=total,
        assets=sum(1 for c in charges if c.amount),
        created_by=ctx.actor.key,
        created_at=ctx.now,
    )
    by_class: dict[str, Decimal] = {}
    by_centre: dict[str, Decimal] = {}
    for i, c in enumerate((c for c in charges if c.amount), start=1):
        run.lines.append(
            DepreciationLine(
                tenant_id=ctx.tenant_id,
                asset_id=c.asset.id,
                line_no=i,
                from_date=c.start,
                to_date=c.end,
                opening=c.opening,
                amount=c.amount,
                source="run",
            )
        )
        acc = asset_class(ctx, c.asset.class_code).depreciation_account
        by_class[acc] = by_class.get(acc, Z) + c.amount
        cc = c.asset.cost_centre or ""
        by_centre[cc] = by_centre.get(cc, Z) + c.amount
    for c in charges:
        c.asset.accumulated += c.amount
        c.asset.depreciated_to = inp.period_end
    ctx.session.add(run)
    ctx.session.flush()
    number = None
    if total:
        je = gl.post(
            ctx,
            on=inp.period_end,
            memo=f"Depreciation for {inp.period_end:%B %Y} ({run.number})",
            lines=[
                gl.Line(ctx.config.coa.mapping["depreciation"], debit=amt, cost_centre=cc or None)
                for cc, amt in sorted(by_centre.items())
            ]
            + [gl.Line(acc, credit=amt) for acc, amt in sorted(by_class.items())],
            source_type=DEPRECIATION,
            source_id=str(run.id),
        )
        run.entry_id, number = je.id, je.number
        ctx.session.flush()
    return {"id": str(run.id), "number": run.number, "total": str(total), "assets": run.assets, "journal": number}


# ------------------------------------------------------------------ disposal


def _dispose_title(ctx: Ctx, inp: S.DisposeAsset) -> str:
    a = ctx.session.get(FixedAsset, inp.asset_id)
    verb = {"sale": "Sell", "scrap": "Scrap", "lost": "Write off"}[inp.kind]
    return f"{verb} {a.number} {a.name}" if a else f"{verb} an asset"


@command(
    "gl.dispose_asset",
    stage="commit",
    effect="destructive",
    doc_type="fixed_asset",
    rule_vars=lambda ctx, inp: {"amount": inp.proceeds},
    amount=lambda ctx, inp: inp.proceeds,
    title=_dispose_title,
)
def dispose_asset(ctx: Ctx, inp: S.DisposeAsset) -> dict[str, Any]:
    """Sell, scrap or write off an asset: depreciation to the day, then cost out and gain or loss in."""
    _enabled(ctx)
    a = get_asset(ctx, inp.asset_id)
    if a.status != "active":
        raise InvalidState(f"{a.number} is {a.status}; only an asset in use can be disposed of")
    on = inp.date or ctx.today
    if on > ctx.today:
        raise InvalidInput("the disposal date cannot be in the future")
    if on < a.put_to_use:
        raise InvalidInput(f"{a.number} was put to use on {a.put_to_use:%d %b %Y}, after that date")
    if a.capitalised_on and on < a.capitalised_on:
        raise InvalidInput(f"{a.number} was capitalised on {a.capitalised_on:%d %b %Y}, after that date")
    if a.depreciated_to and on < a.depreciated_to:
        raise InvalidInput(
            f"{a.number} is depreciated up to {a.depreciated_to:%d %b %Y}; date the disposal on or after it"
        )
    gl.check_open(ctx, on)
    cls = asset_class(ctx, a.class_code)
    m = ctx.config.coa.mapping
    proceeds_acc = inp.proceeds_account or m["bank"]
    if inp.proceeds:
        acc = ctx.session.execute(select(Account).where(Account.code == proceeds_acc)).scalar_one_or_none()
        if acc is None or not acc.is_active or acc.type != "asset" or proceeds_acc in controlled(ctx):
            raise InvalidInput(f"take the sale money into a bank or cash account, not {proceeds_acc}")
    catch = charge(a, _start(a), on) if _start(a) <= on else Charge(a, on, on, a.cost - a.accumulated)
    before = a.accumulated
    after = before + catch.amount
    nbv = a.cost - after
    gain = inp.proceeds - nbv
    lines = [
        gl.Line(m["depreciation"], debit=catch.amount, note=f"to {on:%d %b %Y}", cost_centre=a.cost_centre),
        gl.Line(cls.depreciation_account, debit=before, note="accumulated depreciation"),
        gl.Line(proceeds_acc, debit=inp.proceeds, note="sale proceeds"),
        gl.Line(cls.asset_account, credit=a.cost, note="cost"),
    ]
    if gain > 0:
        lines.append(gl.Line(m["asset_disposal_gain"], credit=gain, cost_centre=a.cost_centre))
    elif gain < 0:
        lines.append(gl.Line(m["asset_disposal_loss"], debit=-gain, cost_centre=a.cost_centre))
    number = next_number(ctx, "asset_disposal", on)
    verb = {"sale": "Sale", "scrap": "Scrapping", "lost": "Write-off"}[inp.kind]
    je = gl.post(
        ctx,
        on=on,
        memo=f"{verb} of {a.number} {a.name} ({number})",
        lines=lines,
        source_type=DISPOSAL,
        source_id=str(a.id),
    )
    if catch.amount:
        ctx.session.add(
            DepreciationLine(
                tenant_id=ctx.tenant_id,
                asset_id=a.id,
                from_date=catch.start,
                to_date=on,
                opening=catch.opening,
                amount=catch.amount,
                source="disposal",
            )
        )
    a.accumulated, a.depreciated_to = after, on
    a.status, a.disposed_on, a.disposal_kind, a.disposal_number = "disposed", on, inp.kind, number
    a.disposal_proceeds, a.disposal_gain, a.disposal_reason, a.disposal_entry_id = inp.proceeds, gain, inp.reason, je.id
    ctx.session.flush()
    return {
        "id": str(a.id),
        "number": number,
        "journal": je.number,
        "book_value": str(nbv),
        "depreciation_to_date": str(catch.amount),
        "gain": str(gain),
    }
