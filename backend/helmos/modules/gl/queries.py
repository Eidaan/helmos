"""Read side of Finance and GL: the chart, ledgers, journals, statements and checks."""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select

from ...kernel.context import Ctx
from ...kernel.errors import NotFound
from ..ledger import service as gl
from ..ledger.models import Account, JournalEntry, JournalLine, PeriodLock
from .commands import SETTLEMENT, controlled, gst_position, rcm_due
from .gst import HEADS

ZERO = Decimal("0")
DEBIT_NORMAL = ("asset", "expense")


def _accounts(ctx: Ctx) -> list[Account]:
    return list(ctx.session.execute(select(Account).order_by(Account.code)).scalars())


def natural(kind: str, net_debit: Decimal) -> Decimal:
    """A balance with the sign people expect: assets and expenses positive when debit."""
    return net_debit if kind in DEBIT_NORMAL else -net_debit


# ------------------------------------------------------------------ chart and ledgers


def list_accounts(ctx: Ctx, as_of: date | None = None) -> list[dict[str, Any]]:
    bal = gl.balances(ctx, end=as_of)
    m = ctx.config.coa.mapping
    roles = {code: key for key, code in m.items()}
    control = set(controlled(ctx))
    return [
        {
            "code": a.code,
            "name": a.name,
            "type": a.type,
            "parent": a.parent_code,
            "is_active": a.is_active,
            "balance": natural(a.type, bal.get(a.code, ZERO)),
            "system_role": roles.get(a.code),
            "control": a.code in control,
        }
        for a in _accounts(ctx)
    ]


def account_ledger(ctx: Ctx, code: str, start: date, end: date, limit: int = 1000) -> dict[str, Any]:
    acc = ctx.session.execute(select(Account).where(Account.code == code)).scalar_one_or_none()
    if acc is None:
        raise NotFound(f"account {code} not found")
    opening = gl.balances(ctx, end=start - timedelta(days=1), codes=[code]).get(code, ZERO)
    rows = ctx.session.execute(
        select(JournalLine, JournalEntry)
        .join(JournalEntry, JournalEntry.id == JournalLine.entry_id)
        .where(JournalLine.account_code == code, JournalEntry.date >= start, JournalEntry.date <= end)
        .order_by(JournalEntry.date, JournalEntry.number, JournalLine.line_no)
        .limit(limit)
    ).all()
    running = opening
    lines = []
    tdr = tcr = ZERO
    for ln, je in rows:
        running += ln.debit - ln.credit
        tdr += ln.debit
        tcr += ln.credit
        lines.append(
            {
                "entry_id": str(je.id),
                "number": je.number,
                "date": je.date,
                "memo": je.memo,
                "source_type": je.source_type,
                "source_id": je.source_id,
                "debit": ln.debit,
                "credit": ln.credit,
                "balance": natural(acc.type, running),
            }
        )
    return {
        "account": {"code": acc.code, "name": acc.name, "type": acc.type, "is_active": acc.is_active},
        "start": start,
        "end": end,
        "opening": natural(acc.type, opening),
        "debits": tdr,
        "credits": tcr,
        "closing": natural(acc.type, running),
        "lines": lines,
        "truncated": len(rows) == limit,
    }


def _entry_summary(je: JournalEntry, total: Decimal, reversed_by: str | None) -> dict[str, Any]:
    return {
        "id": str(je.id),
        "number": je.number,
        "date": je.date,
        "memo": je.memo,
        "source_type": je.source_type,
        "source_id": je.source_id,
        "total": total,
        "created_by": je.created_by,
        "is_reversal": je.reverses_id is not None,
        "reversed_by": reversed_by,
        "auto_reverse_on": je.auto_reverse_on,
    }


def list_journals(
    ctx: Ctx,
    start: date | None = None,
    end: date | None = None,
    source_type: str | None = None,
    limit: int = 200,
) -> list[dict[str, Any]]:
    q = (
        select(JournalEntry, func.sum(JournalLine.debit))
        .join(JournalLine, JournalLine.entry_id == JournalEntry.id)
        .group_by(JournalEntry.id)
        .order_by(JournalEntry.date.desc(), JournalEntry.number.desc())
        .limit(limit)
    )
    if start:
        q = q.where(JournalEntry.date >= start)
    if end:
        q = q.where(JournalEntry.date <= end)
    if source_type:
        q = q.where(JournalEntry.source_type == source_type)
    rows = ctx.session.execute(q).all()
    ids = [je.id for je, _ in rows]
    rev = dict(
        ctx.session.execute(
            select(JournalEntry.reverses_id, JournalEntry.number).where(JournalEntry.reverses_id.in_(ids))
        ).all()
    )
    return [_entry_summary(je, total, rev.get(je.id)) for je, total in rows]


def get_journal(ctx: Ctx, entry_id: uuid.UUID) -> dict[str, Any]:
    je = ctx.session.get(JournalEntry, entry_id)
    if je is None:
        raise NotFound("journal entry not found")
    names = dict(ctx.session.execute(select(Account.code, Account.name)).all())
    reversed_by = ctx.session.execute(
        select(JournalEntry.number).where(JournalEntry.reverses_id == je.id)
    ).scalar_one_or_none()
    reverses = ctx.session.get(JournalEntry, je.reverses_id) if je.reverses_id else None
    total = sum((ln.debit for ln in je.lines), ZERO)
    d = _entry_summary(je, total, reversed_by)
    d["reverses"] = reverses.number if reverses else None
    d["lines"] = [
        {
            "line_no": ln.line_no,
            "account": ln.account_code,
            "name": names.get(ln.account_code, ln.account_code),
            "debit": ln.debit,
            "credit": ln.credit,
            "party_type": ln.party_type,
            "party_id": str(ln.party_id) if ln.party_id else None,
            "note": ln.note,
            "cost_centre": ln.cost_centre,
        }
        for ln in je.lines
    ]
    return d


def journals_for(ctx: Ctx, source_ids: list[str]) -> list[dict[str, Any]]:
    """Journal entries posted by the given documents (reversals included), oldest first."""
    ids = list(
        ctx.session.execute(
            select(JournalEntry.id)
            .where(JournalEntry.source_id.in_(source_ids))
            .order_by(JournalEntry.date, JournalEntry.number)
        ).scalars()
    )
    return [get_journal(ctx, i) for i in ids]


# ------------------------------------------------------------------ statements


def _section(accounts: list[Account], bal: dict[str, Decimal], kinds: tuple[str, ...]) -> tuple[list[dict], Decimal]:
    rows = []
    total = ZERO
    for a in accounts:
        if a.type not in kinds:
            continue
        amt = natural(a.type, bal.get(a.code, ZERO))
        if amt == 0:
            continue
        rows.append({"code": a.code, "name": a.name, "parent": a.parent_code, "amount": amt})
        total += amt
    return rows, total


def profit_and_loss(ctx: Ctx, start: date, end: date) -> dict[str, Any]:
    """Income and expenses for [start, end], next to the period of equal length just before it."""
    accounts = _accounts(ctx)
    days = (end - start).days + 1
    prev_end = start - timedelta(days=1)
    prev_start = prev_end - timedelta(days=days - 1)

    def period(a: date, b: date) -> dict[str, Any]:
        bal = gl.balances(ctx, start=a, end=b)
        income, ti = _section(accounts, bal, ("income",))
        expenses, te = _section(accounts, bal, ("expense",))
        return {
            "start": a,
            "end": b,
            "income": income,
            "expenses": expenses,
            "total_income": ti,
            "total_expenses": te,
            "net_profit": ti - te,
        }

    cur = period(start, end)
    prev = period(prev_start, prev_end)
    return {**cur, "previous": {k: prev[k] for k in ("start", "end", "total_income", "total_expenses", "net_profit")}}


def balance_sheet(ctx: Ctx, as_of: date) -> dict[str, Any]:
    """Assets against liabilities and equity. Profit not yet closed to retained earnings
    shows as the surplus in profit and loss, so the two sides always agree."""
    accounts = _accounts(ctx)
    bal = gl.balances(ctx, end=as_of)
    assets, ta = _section(accounts, bal, ("asset",))
    liabilities, tl = _section(accounts, bal, ("liability",))
    equity, tq = _section(accounts, bal, ("equity",))
    income = sum((natural("income", bal.get(a.code, ZERO)) for a in accounts if a.type == "income"), ZERO)
    expense = sum((natural("expense", bal.get(a.code, ZERO)) for a in accounts if a.type == "expense"), ZERO)
    surplus = income - expense
    if surplus != 0:
        equity.append({"code": None, "name": "Surplus in profit and loss", "parent": None, "amount": surplus})
    total_equity = tq + surplus
    return {
        "as_of": as_of,
        "assets": assets,
        "liabilities": liabilities,
        "equity": equity,
        "total_assets": ta,
        "total_liabilities": tl,
        "total_equity": total_equity,
        "balanced": ta == tl + total_equity,
    }


# ------------------------------------------------------------------ GST


def gst_summary(ctx: Ctx, start: date, end: date) -> dict[str, Any]:
    """Outward supplies by rate (net of credit notes, freight included), tax from the ledger, and what is left to pay."""
    from ..o2c.models import CreditNote, CreditNoteLine, SalesInvoice, SalesInvoiceCharge, SalesInvoiceLine

    home = ctx.config.company.state_code
    grouped: dict[tuple[Decimal, str], dict[str, Any]] = {}
    sources = (
        (
            SalesInvoiceLine,
            SalesInvoice,
            SalesInvoiceLine.invoice_id,
            SalesInvoice.status.notin_(("draft", "cancelled")),
            1,
        ),
        (
            SalesInvoiceCharge,
            SalesInvoice,
            SalesInvoiceCharge.invoice_id,
            SalesInvoice.status.notin_(("draft", "cancelled")),
            1,
        ),
        (CreditNoteLine, CreditNote, CreditNoteLine.note_id, CreditNote.status.in_(("open", "applied")), -1),
    )
    for line, head, fk, live, sign in sources:
        rows = ctx.session.execute(
            select(
                line.gst_rate,
                head.place_of_supply,
                func.sum(line.taxable),
                func.sum(line.cgst),
                func.sum(line.sgst),
                func.sum(line.igst),
                func.array_agg(func.distinct(head.id)),
            )
            .join(head, head.id == fk)
            .where(live, head.date >= start, head.date <= end)
            .group_by(line.gst_rate, head.place_of_supply)
        ).all()
        for rate, pos, taxable, cgst, sgst, igst, ids in rows:
            key = (rate, "intra_state" if pos == home else "inter_state")
            g = grouped.setdefault(
                key,
                {
                    "rate": rate,
                    "supply": key[1],
                    "ids": set(),
                    "notes": set(),
                    "taxable": ZERO,
                    "cgst": ZERO,
                    "sgst": ZERO,
                    "igst": ZERO,
                },
            )
            g["ids" if sign > 0 else "notes"].update(ids)
            for k, v in (("taxable", taxable), ("cgst", cgst), ("sgst", sgst), ("igst", igst)):
                g[k] += sign * (v or ZERO)
    supplies = [
        {"rate": g["rate"], "supply": g["supply"], "invoices": len(g.pop("ids")), "credit_notes": len(g.pop("notes"))}
        | g
        for _, g in sorted(grouped.items(), key=lambda kv: (kv[0][0], kv[0][1]))
    ]
    m = ctx.config.coa.mapping
    out_codes = [m[f"{h}_out"] for h in HEADS]
    in_codes = [m[f"{h}_in"] for h in HEADS if f"{h}_in" in m]
    moved = ctx.session.execute(
        select(JournalLine.account_code, func.sum(JournalLine.debit), func.sum(JournalLine.credit))
        .join(JournalEntry, JournalEntry.id == JournalLine.entry_id)
        .where(
            JournalEntry.date >= start,
            JournalEntry.date <= end,
            JournalEntry.source_type.is_distinct_from(SETTLEMENT),
            JournalLine.account_code.in_(out_codes + in_codes),
        )
        .group_by(JournalLine.account_code)
    ).all()
    mv = {code: (dr or ZERO, cr or ZERO) for code, dr, cr in moved}
    output_tax = {h: mv.get(m[f"{h}_out"], (ZERO, ZERO))[1] - mv.get(m[f"{h}_out"], (ZERO, ZERO))[0] for h in HEADS}
    input_credit = {
        h: mv.get(m[f"{h}_in"], (ZERO, ZERO))[0] - mv.get(m[f"{h}_in"], (ZERO, ZERO))[1]
        for h in HEADS
        if f"{h}_in" in m
    }
    paid = ctx.session.execute(
        select(JournalEntry.number, JournalEntry.date).where(
            JournalEntry.source_type == SETTLEMENT,
            JournalEntry.source_id == f"gst:{end.isoformat()}",
            JournalEntry.reverses_id.is_(None),
        )
    ).first()
    position = gst_position(ctx, end)
    rcm = rcm_due(ctx, end)
    return {
        "start": start,
        "end": end,
        "supplies": supplies,
        "output_tax": output_tax,
        "input_credit": input_credit,
        "position_at_end": position.to_dict(),
        "reverse_charge": rcm,
        "to_pay_from_bank": position.cash_total + rcm,
        "paid": {"number": paid[0], "date": paid[1]} if paid else None,
    }


# ------------------------------------------------------------------ period lock and checks


def lock_status(ctx: Ctx) -> dict[str, Any]:
    rows = ctx.session.execute(select(PeriodLock).order_by(PeriodLock.at.desc()).limit(20)).scalars()
    history = [{"locked_through": p.locked_through, "reason": p.reason, "set_by": p.set_by, "at": p.at} for p in rows]
    return {"locked_through": history[0]["locked_through"] if history else None, "history": history}


def receivables_check(ctx: Ctx) -> dict[str, Any]:
    """The receivables control account against the customer ledger (open invoices less advances and credit notes)."""
    from ..o2c.commands import UNPAID
    from ..o2c.models import CreditNote, Payment, SalesInvoice

    code = ctx.config.coa.mapping["receivable"]
    ledger = gl.balances(ctx, codes=[code]).get(code, ZERO)
    open_items = ctx.session.execute(
        select(func.coalesce(func.sum(SalesInvoice.outstanding), 0)).where(SalesInvoice.status.in_(UNPAID))
    ).scalar_one()
    advances = ctx.session.execute(select(func.coalesce(func.sum(Payment.unallocated), 0))).scalar_one()
    credits = ctx.session.execute(
        select(func.coalesce(func.sum(CreditNote.unapplied), 0)).where(CreditNote.status == "open")
    ).scalar_one()
    sub = Decimal(open_items) - Decimal(advances) - Decimal(credits)
    return {"account": code, "ledger": ledger, "subledger": sub, "difference": ledger - sub}


def payables_check(ctx: Ctx) -> dict[str, Any]:
    """The trade payables control account against the supplier ledger (open bills less advances
    and open debit notes)."""
    from ..p2p.models import PurchaseBill, SupplierDebitNote, SupplierPayment
    from ..p2p.service import OPEN_BILL

    code = ctx.config.coa.mapping["payable"]
    ledger = -gl.balances(ctx, codes=[code]).get(code, ZERO)
    open_items = ctx.session.execute(
        select(func.coalesce(func.sum(PurchaseBill.outstanding), 0)).where(PurchaseBill.status.in_(OPEN_BILL))
    ).scalar_one()
    advances = ctx.session.execute(select(func.coalesce(func.sum(SupplierPayment.unallocated), 0))).scalar_one()
    notes = ctx.session.execute(
        select(func.coalesce(func.sum(SupplierDebitNote.unapplied), 0)).where(SupplierDebitNote.status == "open")
    ).scalar_one()
    sub = Decimal(open_items) - Decimal(advances) - Decimal(notes)
    return {"account": code, "ledger": ledger, "subledger": sub, "difference": ledger - sub}


def output_gst_check(ctx: Ctx) -> dict[str, Any]:
    """Output GST in the ledger against tax on live invoices less credit notes, less GST already paid."""
    from ..o2c.models import CreditNote, SalesInvoice

    m = ctx.config.coa.mapping
    codes = [m[f"{h}_out"] for h in HEADS]
    ledger = -sum(gl.balances(ctx, codes=codes).values(), ZERO)
    on_invoices = ctx.session.execute(
        select(func.coalesce(func.sum(SalesInvoice.cgst + SalesInvoice.sgst + SalesInvoice.igst), 0)).where(
            SalesInvoice.status.notin_(("draft", "cancelled"))
        )
    ).scalar_one()
    on_notes = ctx.session.execute(
        select(func.coalesce(func.sum(CreditNote.cgst + CreditNote.sgst + CreditNote.igst), 0)).where(
            CreditNote.status.in_(("open", "applied"))
        )
    ).scalar_one()
    paid = sum(gl.balances(ctx, codes=codes, source_type=SETTLEMENT).values(), ZERO)
    expected = Decimal(on_invoices) - Decimal(on_notes) - paid
    return {"accounts": codes, "ledger": ledger, "expected": expected, "difference": ledger - expected}


# ------------------------------------------------------------------ dashboard


def _month_starts(today: date, months: int) -> list[date]:
    first = today.replace(day=1)
    out = []
    for _ in range(months):
        out.append(first)
        first = (first - timedelta(days=1)).replace(day=1)
    return out[::-1]


def _fy_start(today: date) -> date:
    """Indian financial year: 1 April to 31 March."""
    return date(today.year if today.month >= 4 else today.year - 1, 4, 1)


def dashboard(ctx: Ctx, months: int = 6) -> dict[str, Any]:
    """Month by month figures a finance head reads first: what was billed and collected,
    profit, and the cash in hand and bank at each month end. Plus where this year's
    money went and how many months of spending the cash covers."""
    from ..o2c import queries as o2c

    accounts = _accounts(ctx)
    kinds = {a.code: a.type for a in accounts}
    mapping = ctx.config.coa.mapping
    cash_codes = [c for c in (mapping.get("bank"), mapping.get("cash")) if c]
    cash_codes += [a.code for a in accounts if a.parent_code in cash_codes and a.code not in cash_codes]
    today = ctx.today

    rows = []
    for start in _month_starts(today, months):
        nxt = (start + timedelta(days=32)).replace(day=1)
        end = min(nxt - timedelta(days=1), today)
        bal = gl.balances(ctx, start=start, end=end)
        income = sum((natural("income", v) for k, v in bal.items() if kinds.get(k) == "income"), ZERO)
        expenses = sum((natural("expense", v) for k, v in bal.items() if kinds.get(k) == "expense"), ZERO)
        sales = o2c.sales_summary(ctx, start, end)
        cash = sum(gl.balances(ctx, end=end, codes=cash_codes).values(), ZERO) if cash_codes else ZERO
        rows.append(
            {
                "month": start.strftime("%Y-%m"),
                "start": start,
                "end": end,
                "income": income,
                "expenses": expenses,
                "net_profit": income - expenses,
                "invoiced": sales["gross"],
                "collected": sales["collected"],
                "cash": cash,
            }
        )

    fy = _fy_start(today)
    spent = gl.balances(ctx, start=fy, end=today)
    names = {a.code: a.name for a in accounts}
    mix = sorted(
        ((names[k], natural("expense", v)) for k, v in spent.items() if kinds.get(k) == "expense"),
        key=lambda x: -x[1],
    )
    mix = [(n, v) for n, v in mix if v > 0]
    top, rest = mix[:5], mix[5:]
    expense_mix = [{"name": n, "amount": v} for n, v in top]
    if rest:
        expense_mix.append({"name": "Everything else", "amount": sum((v for _, v in rest), ZERO)})

    cash_now = rows[-1]["cash"] if rows else ZERO
    full = [r for r in rows[:-1] if r["expenses"] > 0][-3:]
    burn = sum((r["expenses"] for r in full), ZERO) / len(full) if full else ZERO
    receivable = mapping.get("receivable")
    owed_to_us = (
        natural("asset", gl.balances(ctx, end=today, codes=[receivable]).get(receivable, ZERO)) if receivable else ZERO
    )
    payable = mapping.get("payable")
    we_owe = natural("liability", gl.balances(ctx, end=today, codes=[payable]).get(payable, ZERO)) if payable else ZERO
    return {
        "as_of": today,
        "months": rows,
        "fy_start": fy,
        "expense_mix": expense_mix,
        "cash_now": cash_now,
        "receivables_now": owed_to_us,
        "payables_now": we_owe,
        "monthly_spend": burn.quantize(Decimal("0.01")) if burn else ZERO,
        "cover_months": (cash_now / burn).quantize(Decimal("0.1")) if burn > 0 else None,
    }
