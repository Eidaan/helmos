"""Read side of the fixed asset register, recurring journals and the month-end close."""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select

from ...kernel.context import Ctx
from ...kernel.errors import InvalidInput, InvalidState, NotFound
from ..ledger import service as gl
from ..ledger.models import Account, JournalEntry
from . import assets as A
from . import recurring as R
from .models import DepreciationLine, DepreciationRun, FixedAsset, RecurringJournal
from .queries import get_journal

Z = Decimal("0")


def _asset_row(a: FixedAsset, label: str) -> dict[str, Any]:
    return {
        "id": str(a.id),
        "number": a.number,
        "name": a.name,
        "class_code": a.class_code,
        "class_label": label,
        "status": a.status,
        "location": a.location,
        "custodian": a.custodian,
        "cost_centre": a.cost_centre,
        "cost": a.cost,
        "accumulated": a.accumulated,
        "book_value": a.cost - a.accumulated,
        "residual": a.residual,
        "method": a.method,
        "put_to_use": a.put_to_use,
        "capitalised_on": a.capitalised_on,
        "depreciated_to": a.depreciated_to,
        "disposed_on": a.disposed_on,
    }


def asset_register(ctx: Ctx, status: str | None = None) -> dict[str, Any]:
    """Every asset, and a per-class summary tied out to the ledger."""
    classes = ctx.config.assets.classes
    q = select(FixedAsset).order_by(FixedAsset.number)
    if status:
        q = q.where(FixedAsset.status == status)
    assets = list(ctx.session.execute(q).scalars())
    rows = [_asset_row(a, classes[a.class_code].label if a.class_code in classes else a.class_code) for a in assets]
    codes = [c for cls in classes.values() for c in (cls.asset_account, cls.depreciation_account)]
    m = ctx.config.coa.mapping
    clearing = m.get("asset_clearing")
    bal = gl.balances(ctx, codes=codes + ([clearing] if clearing else []))
    live = list(ctx.session.execute(select(FixedAsset).where(FixedAsset.status == "active")).scalars())
    summary = []
    for code, cls in classes.items():
        mine = [a for a in live if a.class_code == code]
        cost, acc = sum((a.cost for a in mine), Z), sum((a.accumulated for a in mine), Z)
        gl_cost, gl_acc = bal.get(cls.asset_account, Z), -bal.get(cls.depreciation_account, Z)
        summary.append(
            {
                "class_code": code,
                "label": cls.label,
                "method": cls.method,
                "life_years": cls.life_years,
                "wdv_rate": cls.wdv_rate,
                "asset_account": cls.asset_account,
                "depreciation_account": cls.depreciation_account,
                "assets": len(mine),
                "cost": cost,
                "accumulated": acc,
                "book_value": cost - acc,
                "ledger_cost": gl_cost,
                "ledger_accumulated": gl_acc,
                "difference": (gl_cost - cost) + (gl_acc - acc),
            }
        )
    return {
        "rows": rows,
        "classes": summary,
        "clearing": {"account": clearing, "balance": bal.get(clearing, Z) if clearing else Z},
        "last_run": A.last_run(ctx),
        "drafts": sum(1 for a in assets if a.status == "draft"),
        "capitalise_above": ctx.config.assets.capitalise_above,
    }


def asset_detail(ctx: Ctx, asset_id: uuid.UUID) -> dict[str, Any]:
    a = ctx.session.get(FixedAsset, asset_id)
    if a is None:
        raise NotFound("asset not found")
    classes = ctx.config.assets.classes
    d = _asset_row(a, classes[a.class_code].label if a.class_code in classes else a.class_code)
    run_numbers = dict(ctx.session.execute(select(DepreciationRun.id, DepreciationRun.number)).all())
    lines = ctx.session.execute(
        select(DepreciationLine).where(DepreciationLine.asset_id == a.id).order_by(DepreciationLine.to_date)
    ).scalars()
    d.update(
        {
            "serial_no": a.serial_no,
            "supplier": a.supplier,
            "bill_id": str(a.bill_id) if a.bill_id else None,
            "life_months": a.life_months,
            "wdv_rate": a.wdv_rate,
            "credit_account": a.credit_account,
            "notes": a.notes,
            "created_by": a.created_by,
            "created_at": a.created_at,
            "disposal": None
            if a.status != "disposed"
            else {
                "number": a.disposal_number,
                "date": a.disposed_on,
                "kind": a.disposal_kind,
                "proceeds": a.disposal_proceeds,
                "gain": a.disposal_gain,
                "reason": a.disposal_reason,
            },
            "history": [
                {
                    "run": run_numbers.get(ln.run_id) if ln.run_id else None,
                    "source": ln.source,
                    "from_date": ln.from_date,
                    "to_date": ln.to_date,
                    "opening": ln.opening,
                    "amount": ln.amount,
                    "closing": ln.opening - ln.amount,
                }
                for ln in lines
            ],
        }
    )
    run_ids = [
        str(r)
        for r in ctx.session.execute(
            select(DepreciationLine.run_id).where(
                DepreciationLine.asset_id == a.id, DepreciationLine.run_id.is_not(None)
            )
        ).scalars()
    ]
    ids = [
        e
        for e in ctx.session.execute(
            select(JournalEntry.id)
            .where(JournalEntry.source_id.in_([str(a.id), *run_ids]))
            .order_by(JournalEntry.date, JournalEntry.number)
        ).scalars()
    ]
    d["journals"] = [get_journal(ctx, i) for i in ids]
    d["forecast"] = forecast(a) if a.status != "disposed" else []
    return d


def forecast(a: FixedAsset, months: int = 12) -> list[dict[str, Any]]:
    """Depreciation for the next months, assuming nothing changes."""
    start = A._start(a)
    out = []
    acc = a.accumulated
    d = start
    for _ in range(months):
        end = A.month_end(d)
        c = A.charge(a, d, end, acc)
        if not c.amount and acc >= a.cost - a.residual:
            break
        acc += c.amount
        out.append({"month": end, "amount": c.amount, "book_value": a.cost - acc})
        d = end + timedelta(days=1)
    return out


def depreciation_preview(ctx: Ctx, period_end: date) -> dict[str, Any]:
    """What a run for ``period_end`` would post, without posting it."""
    problem = None
    try:
        A.check_run_date(ctx, period_end)
        gl.check_open(ctx, period_end)
    except (InvalidInput, InvalidState) as exc:  # shown as the reason it cannot run
        problem = str(exc)
    charges = A.run_charges(ctx, period_end) if period_end == A.month_end(period_end) else []
    classes = ctx.config.assets.classes
    return {
        "period_end": period_end,
        "problem": problem,
        "total": sum((c.amount for c in charges), Z),
        "lines": [
            {
                "asset_id": str(c.asset.id),
                "number": c.asset.number,
                "name": c.asset.name,
                "class_label": classes[c.asset.class_code].label if c.asset.class_code in classes else "",
                "method": c.asset.method,
                "from_date": c.start,
                "to_date": c.end,
                "opening": c.opening,
                "amount": c.amount,
                "closing": c.opening - c.amount,
            }
            for c in charges
            if c.amount
        ],
    }


def next_run_date(ctx: Ctx) -> date:
    last = A.last_run(ctx)
    if last is not None:
        return A.month_end(last + timedelta(days=1))
    first = ctx.session.execute(
        select(func.min(FixedAsset.put_to_use)).where(FixedAsset.status == "active")
    ).scalar_one_or_none()
    ref = first or ctx.today
    return A.month_end(ref)


def list_runs(ctx: Ctx) -> list[dict[str, Any]]:
    numbers = dict(ctx.session.execute(select(JournalEntry.id, JournalEntry.number)).all())
    runs = ctx.session.execute(select(DepreciationRun).order_by(DepreciationRun.period_end.desc())).scalars()
    return [
        {
            "id": str(r.id),
            "number": r.number,
            "period_end": r.period_end,
            "total": r.total,
            "assets": r.assets,
            "journal": numbers.get(r.entry_id) if r.entry_id else None,
            "entry_id": str(r.entry_id) if r.entry_id else None,
            "created_by": r.created_by,
        }
        for r in runs
    ]


# ------------------------------------------------------------------ recurring journals


def list_recurring(ctx: Ctx) -> dict[str, Any]:
    names = dict(ctx.session.execute(select(Account.code, Account.name)).all())
    rows = ctx.session.execute(
        select(RecurringJournal).order_by(RecurringJournal.status, RecurringJournal.name)
    ).scalars()
    today = ctx.today
    out = []
    for rj in rows:
        out.append(
            {
                "id": str(rj.id),
                "name": rj.name,
                "memo": rj.memo,
                "frequency": rj.frequency,
                "day": rj.day,
                "start_date": rj.start_date,
                "end_date": rj.end_date,
                "next_date": rj.next_date,
                "auto_reverse": rj.auto_reverse,
                "status": rj.status,
                "total": rj.total,
                "posted_count": rj.posted_count,
                "last_posted_on": rj.last_posted_on,
                "due": rj.status == "active" and rj.next_date is not None and rj.next_date <= today,
                "lines": [ln | {"name": names.get(ln["account"], ln["account"])} for ln in rj.lines],
                "created_by": rj.created_by,
            }
        )
    reversals = R.due_reversals(ctx, today)
    return {
        "rows": out,
        "due": sum(1 for r in out if r["due"]),
        "due_reversals": [{"id": str(je.id), "number": je.number, "on": je.auto_reverse_on} for je in reversals],
    }


def recurring_entries(ctx: Ctx, rid: uuid.UUID) -> list[dict[str, Any]]:
    ids = ctx.session.execute(
        select(JournalEntry.id)
        .where(JournalEntry.source_id == str(rid))
        .order_by(JournalEntry.date.desc(), JournalEntry.number.desc())
        .limit(60)
    ).scalars()
    return [get_journal(ctx, i) for i in ids]


# ------------------------------------------------------------------ month end


def month_end_status(ctx: Ctx) -> dict[str, Any]:
    """The routine steps a month-end close waits on, besides the ledger checks."""
    today = ctx.today
    out: dict[str, Any] = {}
    due = R.due_templates(ctx, today)
    out["recurring"] = {
        "due": len(due),
        "names": [r.name for r in due[:5]],
        "reversals_due": len(R.due_reversals(ctx, today)),
    }
    if ctx.config.assets.enabled:
        nxt = next_run_date(ctx)
        reg = asset_register(ctx, status="active")
        out["depreciation"] = {
            "last_run": A.last_run(ctx),
            "next_period": nxt,
            "can_run": nxt <= today,
            "drafts": ctx.session.execute(
                select(func.count()).select_from(FixedAsset).where(FixedAsset.status == "draft")
            ).scalar_one(),
            "clearing": reg["clearing"],
            "difference": sum((c["difference"] for c in reg["classes"]), Z),
        }
    return out
