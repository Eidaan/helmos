"""Finance and GL commands: accounts, manual journals, reversals, period close and GST payment.

Rules the books keep, whoever calls:

* Posted entries are never edited. A mistake is fixed with a reversal entry.
* Nothing posts on or before the closing date. Reopening needs an administrator.
* Manual journals cannot touch a control account (receivables, payables, goods received not
  invoiced, stock, work in progress, payroll, fixed assets), because the subledger that keeps
  it would no longer agree with the books. Use the document that owns it instead.
* Documents (invoices, receipts) are reversed from their own document, not from here.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import aliased

from ...kernel.commands import command
from ...kernel.context import Ctx
from ...kernel.errors import InvalidInput, InvalidState, NotFound
from ...kernel.money import inr
from ...kernel.text import count
from ..ledger import service as gl
from ..ledger.models import Account, JournalEntry, PeriodLock
from . import schemas as S
from .gst import HEADS, SetOff, set_off

ZERO = Decimal("0")
# Accounts kept by a subledger: documents post to them, people do not.
CONTROL_KEYS = {"receivable": "the customer ledger", "payable": "the supplier ledger", "grni": "goods receipts"}
GST_KEYS = ("cgst_out", "sgst_out", "igst_out", "cgst_in", "sgst_in", "igst_in")
MANUAL = "manual"
SETTLEMENT = "gst_settlement"
RECURRING = "recurring"
HOW = {
    "the stock ledger": "use a stock entry or a delivery instead",
    "the work orders": "issue, finish or close a work order instead",
    "payroll": "run payroll or record the statutory payment instead",
    "the supplier ledger": "use a supplier bill, payment or debit note instead",
    "goods receipts": "receive goods or post the supplier bill instead",
    "the fixed asset register": "capitalise, depreciate or dispose of the asset instead",
}


def mapped(ctx: Ctx, keys: tuple[str, ...]) -> set[str]:
    m = ctx.config.coa.mapping
    return {m[k] for k in keys if k in m}


def controlled(ctx: Ctx) -> dict[str, str]:
    """Accounts that only documents may post to, with the subledger that keeps each."""
    m = ctx.config.coa.mapping
    out = {m[k]: who for k, who in CONTROL_KEYS.items() if k in m}
    if ctx.config.inventory.enabled and "inventory" in m:
        out[m["inventory"]] = "the stock ledger"
    if ctx.config.manufacturing.enabled and "wip" in m:
        out[m["wip"]] = "the work orders"
    if ctx.config.hr.enabled:
        for k in ("salary_payable", "pf_payable", "esi_payable", "pt_payable", "tds_salary_payable"):
            if k in m:
                out[m[k]] = "payroll"
    if ctx.config.assets.enabled:
        for cls in ctx.config.assets.classes.values():
            out[cls.asset_account] = "the fixed asset register"
            out[cls.depreciation_account] = "the fixed asset register"
    return out


def check_uncontrolled(ctx: Ctx, accounts: set[str]) -> None:
    """Refuse lines on accounts that a subledger keeps."""
    keepers = controlled(ctx)
    blocked = sorted(accounts & set(keepers))
    if blocked:
        code = blocked[0]
        how = HOW.get(keepers[code], "use an invoice, a receipt or a cancellation instead")
        raise InvalidInput(f"account {code} is kept by {keepers[code]}; {how}")


def _account(ctx: Ctx, code: str) -> Account:
    acc = ctx.session.execute(select(Account).where(Account.code == code)).scalar_one_or_none()
    if acc is None:
        raise NotFound(f"account {code} not found")
    return acc


# ------------------------------------------------------------------ accounts


@command("gl.create_account", stage="commit", doc_type="account")
def create_account(ctx: Ctx, inp: S.CreateAccount) -> dict[str, Any]:
    """Add an account to the chart. A sub-account takes its type from its group account."""
    if ctx.session.execute(select(Account.id).where(Account.code == inp.code)).first():
        raise InvalidInput(f"account {inp.code} already exists")
    if inp.parent:
        parent = _account(ctx, inp.parent)
        if inp.type and inp.type != parent.type:
            raise InvalidInput(
                f"{inp.parent} is a group of {parent.type} accounts, so {inp.code} must be {parent.type} too"
            )
        kind = parent.type
    elif inp.type:
        kind = inp.type
    else:
        raise InvalidInput("a top-level account needs a type")
    acc = Account(tenant_id=ctx.tenant_id, code=inp.code, name=inp.name, type=kind, parent_code=inp.parent)
    ctx.session.add(acc)
    ctx.session.flush()
    return {"id": str(acc.id), "code": acc.code, "name": acc.name, "type": acc.type}


@command("gl.update_account", stage="commit", doc_type="account")
def update_account(ctx: Ctx, inp: S.UpdateAccount) -> dict[str, Any]:
    """Rename an account or switch it off. Accounts in use by the system or holding a balance stay on."""
    acc = _account(ctx, inp.code)
    if inp.name is not None:
        acc.name = inp.name
    if inp.is_active is False and acc.is_active:
        if acc.code in set(ctx.config.coa.mapping.values()):
            raise InvalidState(f"{acc.code} is used for automatic postings and cannot be switched off")
        bal = gl.balances(ctx, codes=[acc.code]).get(acc.code, ZERO)
        if bal != 0:
            raise InvalidState(f"{acc.code} has a balance of {inr(bal)}; move it before switching the account off")
        live_children = ctx.session.execute(
            select(func.count()).select_from(Account).where(Account.parent_code == acc.code, Account.is_active)
        ).scalar_one()
        if live_children:
            raise InvalidState(f"{acc.code} still has {count(live_children, 'active sub-account')}")
    if inp.is_active is not None:
        acc.is_active = inp.is_active
    ctx.session.flush()
    return {"code": acc.code, "name": acc.name, "is_active": acc.is_active}


# ------------------------------------------------------------------ manual journals


def _journal_total(inp: S.PostJournal) -> Decimal:
    return sum((ln.debit for ln in inp.lines), ZERO)


def _journal_vars(ctx: Ctx, inp: S.PostJournal) -> dict[str, Any]:
    used = {ln.account for ln in inp.lines}
    on = inp.date or ctx.today
    m = ctx.config.coa.mapping
    return {
        "total": _journal_total(inp),
        "touches_gst": bool(used & mapped(ctx, GST_KEYS)),
        "touches_cash": m.get("cash") in used,
        "touches_suspense": m.get("suspense") in used,
        "is_backdated": on < ctx.today,
        "days_back": max((ctx.today - on).days, 0),
    }


def _journal_title(ctx: Ctx, inp: S.PostJournal) -> str:
    return f"Journal: {inp.memo[:80]} ({inr(_journal_total(inp))})"


@command(
    "gl.post_journal",
    stage="commit",
    doc_type="journal",
    rule_vars=_journal_vars,
    amount=lambda ctx, inp: _journal_total(inp),
    title=_journal_title,
)
def post_journal(ctx: Ctx, inp: S.PostJournal) -> dict[str, Any]:
    """Post a balanced manual journal, such as rent paid, salaries or a correction."""
    on = inp.date or ctx.today
    if on > ctx.today:
        raise InvalidInput("a journal cannot be dated in the future")
    check_uncontrolled(ctx, {ln.account for ln in inp.lines})
    if inp.reverse_on is not None:
        if inp.reverse_on <= on:
            raise InvalidInput("the reversal date must be after the journal date")
        if (inp.reverse_on - on).days > 366:
            raise InvalidInput("an accrual reverses within a year of its date")
    memo = inp.memo if not inp.reference else f"{inp.memo} (ref {inp.reference})"
    je = gl.post(
        ctx,
        on=on,
        memo=memo,
        lines=[
            gl.Line(ln.account, debit=ln.debit, credit=ln.credit, note=ln.note, cost_centre=ln.cost_centre)
            for ln in inp.lines
        ],
        source_type=MANUAL,
        auto_reverse_on=inp.reverse_on,
    )
    return {
        "id": str(je.id),
        "number": je.number,
        "date": je.date,
        "total": str(_journal_total(inp)),
        "reverses_on": inp.reverse_on,
    }


def _reverse_title(ctx: Ctx, inp: S.ReverseJournal) -> str:
    je = ctx.session.get(JournalEntry, inp.entry_id)
    return f"Reverse {je.number}" if je else "Reverse a journal"


@command("gl.reverse_journal", stage="commit", effect="destructive", doc_type="journal", title=_reverse_title)
def reverse_journal(ctx: Ctx, inp: S.ReverseJournal) -> dict[str, Any]:
    """Cancel a manual or recurring journal, or a GST payment, with an equal and opposite entry."""
    je = ctx.session.get(JournalEntry, inp.entry_id)
    if je is None:
        raise NotFound("journal entry not found")
    if je.source_type not in (MANUAL, SETTLEMENT, RECURRING):
        raise InvalidState(f"{je.number} comes from a {je.source_type or 'system'} document; cancel the document")
    if je.reverses_id is not None:
        raise InvalidState(f"{je.number} is itself a reversal; post a new journal instead")
    on = inp.date or ctx.today
    if on > ctx.today:
        raise InvalidInput("a reversal cannot be dated in the future")
    if on < je.date:
        raise InvalidInput(f"a reversal cannot be dated before the entry it reverses ({je.date.isoformat()})")
    rev = gl.reverse(ctx, je.id, on=on, memo=f"Reversal of {je.number}: {inp.reason}")
    return {"id": str(rev.id), "number": rev.number, "reverses": je.number}


# ------------------------------------------------------------------ period close


def _lock_vars(ctx: Ctx, inp: S.LockPeriod) -> dict[str, Any]:
    current = gl.locked_through(ctx)
    return {"reopens": current is not None and inp.through < current, "current_lock": current}


def _lock_title(ctx: Ctx, inp: S.LockPeriod) -> str:
    current = gl.locked_through(ctx)
    if current is not None and inp.through < current:
        return f"Reopen the books after {inp.through:%d %b %Y}"
    return f"Close the books up to {inp.through:%d %b %Y}"


@command("gl.lock_period", stage="commit", doc_type="period", rule_vars=_lock_vars, title=_lock_title)
def lock_period(ctx: Ctx, inp: S.LockPeriod) -> dict[str, Any]:
    """Close the books up to a date, or move the closing date back to reopen a period."""
    from ..o2c.models import SalesInvoice  # local: o2c posts to the ledger, not the other way round

    if inp.through >= ctx.today:
        raise InvalidInput("the books can be closed up to yesterday at the latest")
    current = gl.locked_through(ctx)
    if current == inp.through:
        raise InvalidState(f"the books are already closed up to {current.isoformat()}")
    if current is None or inp.through > current:
        drafts = ctx.session.execute(
            select(func.count())
            .select_from(SalesInvoice)
            .where(SalesInvoice.status == "draft", SalesInvoice.date <= inp.through)
        ).scalar_one()
        if drafts:
            raise InvalidState(
                f"{count(drafts, 'draft invoice')} are dated on or before {inp.through.isoformat()}; "
                "submit or redate them first"
            )
    ctx.session.add(
        PeriodLock(tenant_id=ctx.tenant_id, locked_through=inp.through, reason=inp.reason, set_by=ctx.actor.key)
    )
    ctx.session.flush()
    return {"locked_through": inp.through, "previous": current}


# ------------------------------------------------------------------ GST payment


def gst_position(ctx: Ctx, period_end: date) -> SetOff:
    """Tax owed and credit held at the end of a period, net of every GST payment posted so far."""
    m = ctx.config.coa.mapping
    out = {h: m[f"{h}_out"] for h in HEADS if f"{h}_out" in m}
    inn = {h: m[f"{h}_in"] for h in HEADS if f"{h}_in" in m}
    codes = list(out.values()) + list(inn.values())
    bal = gl.balances(ctx, end=period_end, codes=codes)
    later = gl.balances(ctx, start=period_end + timedelta(days=1), codes=codes, source_type=SETTLEMENT)
    net = {c: bal.get(c, ZERO) + later.get(c, ZERO) for c in codes}
    return set_off(
        {h: -net[c] for h, c in out.items()},
        {h: net[c] for h, c in inn.items()},
    )


def rcm_due(ctx: Ctx, period_end: date) -> Decimal:
    """Tax owed under reverse charge at the end of a period, net of payments posted since.

    Section 49(4) lets input tax credit pay only output tax, so reverse-charge tax is paid in cash.
    """
    code = ctx.config.coa.mapping.get("rcm_payable")
    if not code:
        return ZERO
    bal = gl.balances(ctx, end=period_end, codes=[code]).get(code, ZERO)
    later = gl.balances(ctx, start=period_end + timedelta(days=1), codes=[code], source_type=SETTLEMENT).get(code, ZERO)
    return max(-(bal + later), ZERO)


def _settled(ctx: Ctx) -> list[tuple[str, JournalEntry]]:
    """Live (not reversed) GST payments as (period_end, entry)."""
    rev = aliased(JournalEntry)
    rows = ctx.session.execute(
        select(JournalEntry)
        .outerjoin(rev, rev.reverses_id == JournalEntry.id)
        .where(JournalEntry.source_type == SETTLEMENT, JournalEntry.reverses_id.is_(None), rev.id.is_(None))
    ).scalars()
    return sorted(((je.source_id or "").removeprefix("gst:"), je) for je in rows)


def _settle_amount(ctx: Ctx, inp: S.SettleGst) -> Decimal | None:
    return gst_position(ctx, inp.period_end).cash_total + rcm_due(ctx, inp.period_end)


def _settle_title(ctx: Ctx, inp: S.SettleGst) -> str:
    return f"Pay GST for the period ending {inp.period_end:%d %b %Y}"


@command(
    "gl.settle_gst",
    stage="commit",
    effect="destructive",
    doc_type="gst_return",
    amount=_settle_amount,
    title=_settle_title,
)
def settle_gst(ctx: Ctx, inp: S.SettleGst) -> dict[str, Any]:
    """Set off input tax credit against output GST for a period and post the cash paid from the bank."""
    on = inp.date or ctx.today
    if on > ctx.today:
        raise InvalidInput("the payment date cannot be in the future")
    if inp.period_end > on:
        raise InvalidInput("a period can be paid only after it ends")
    done = _settled(ctx)
    key = inp.period_end.isoformat()
    if any(p == key for p, _ in done):
        raise InvalidState(f"GST for the period ending {key} is already paid")
    if done and done[-1][0] > key:
        raise InvalidState(f"a later period ({done[-1][0]}) is already paid; reverse it first to pay an earlier one")
    m = ctx.config.coa.mapping
    bank = inp.bank_account or m["bank"]
    acc = _account(ctx, bank)
    if acc.type != "asset":
        raise InvalidInput(f"{bank} is not a bank or cash account")
    so = gst_position(ctx, inp.period_end)
    rcm = rcm_due(ctx, inp.period_end)
    if sum(so.liability.values(), ZERO) == 0 and rcm == 0:
        raise InvalidState(f"no GST is owed for the period ending {key}")
    lines = [gl.Line(m[f"{h}_out"], debit=so.liability[h]) for h in HEADS]
    lines += [gl.Line(m[f"{h}_in"], credit=amt) for h, amt in so.credit_used.items()]
    if rcm:
        lines.append(gl.Line(m["rcm_payable"], debit=rcm))
    lines.append(gl.Line(bank, credit=so.cash_total + rcm))
    memo = f"GST payment for the period ending {inp.period_end:%d %b %Y}"
    if inp.reference:
        memo += f" (ref {inp.reference})"
    je = gl.post(ctx, on=on, memo=memo, lines=lines, source_type=SETTLEMENT, source_id=f"gst:{key}")
    return {
        "id": str(je.id),
        "number": je.number,
        "paid_from_bank": str(so.cash_total + rcm),
        "reverse_charge_paid": str(rcm),
        "credit_used": {h: str(v) for h, v in so.credit_used.items()},
        "set_off": so.to_dict(),
    }
