"""Posting balanced journal entries.

Invariants: every entry balances (checked here and again by a deferred database trigger),
lines are one-sided and non-negative, and posted entries are never edited: a correction
is a reversal entry that points back at the original.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select

from ...kernel.config import CompanyConfig
from ...kernel.context import Ctx
from ...kernel.errors import InvalidInput, InvalidState
from ...kernel.numbering import next_number
from .models import Account, CostCentre, JournalEntry, JournalLine, PeriodLock

CENT = Decimal("0.01")


@dataclass(frozen=True)
class Line:
    account: str
    debit: Decimal = Decimal("0")
    credit: Decimal = Decimal("0")
    party_type: str | None = None
    party_id: uuid.UUID | None = None
    note: str = ""
    cost_centre: str | None = None


def seed_accounts(ctx: Ctx, config: CompanyConfig) -> int:
    existing = set(ctx.session.execute(select(Account.code)).scalars())
    n = 0
    for a in config.coa.accounts:
        if a.code not in existing:
            ctx.session.add(
                Account(tenant_id=ctx.tenant_id, code=a.code, name=a.name, type=a.type, parent_code=a.parent)
            )
            n += 1
    ctx.session.flush()
    return n


def locked_through(ctx: Ctx) -> date | None:
    """The last date of the closed books, or None when nothing is closed."""
    return ctx.session.execute(
        select(PeriodLock.locked_through).order_by(PeriodLock.at.desc(), PeriodLock.id.desc()).limit(1)
    ).scalar_one_or_none()


def check_open(ctx: Ctx, on: date) -> None:
    lock = locked_through(ctx)
    if lock is not None and on <= lock:
        raise InvalidState(
            f"the books are closed up to {lock.isoformat()}; post this on a later date or reopen the period"
        )


PNL_TYPES = ("income", "expense")


def check_cost_centres(ctx: Ctx, lines: list[tuple[str, str, str | None]], *, reversal: bool = False) -> None:
    """Each (account, account type, cost centre): a centre must exist, be in use, and sit on an
    income or expense line, because balance sheet accounts belong to the company as a whole."""
    used = {cc for _, _, cc in lines if cc}
    if not used:
        return
    for account, kind, cc in lines:
        if cc and kind not in PNL_TYPES:
            raise InvalidInput(
                f"cost centres go on income and expense lines; {account} is a {kind} account, so leave it blank"
            )
    found = dict(
        ctx.session.execute(select(CostCentre.code, CostCentre.is_active).where(CostCentre.code.in_(used))).all()
    )
    missing = sorted(used - set(found))
    if missing:
        raise InvalidInput(f"unknown cost centre {missing[0]}")
    off = sorted(c for c in used if not found[c])
    if off and not reversal:  # a reversal undoes what was posted, even on a centre since switched off
        raise InvalidInput(f"cost centre {off[0]} is switched off")


def post(
    ctx: Ctx,
    *,
    on: date,
    memo: str,
    lines: list[Line],
    source_type: str | None = None,
    source_id: str | None = None,
    reverses: uuid.UUID | None = None,
    auto_reverse_on: date | None = None,
) -> JournalEntry:
    clean = [ln for ln in lines if ln.debit != 0 or ln.credit != 0]
    if len(clean) < 2:
        raise InvalidInput("a journal entry needs at least two non-zero lines")
    for ln in clean:
        if ln.debit < 0 or ln.credit < 0 or (ln.debit and ln.credit):
            raise InvalidInput("each line is a positive debit or a positive credit")
        if ln.debit.quantize(CENT) != ln.debit or ln.credit.quantize(CENT) != ln.credit:
            raise InvalidInput("amounts must be in whole paise")
    dr = sum((ln.debit for ln in clean), Decimal("0"))
    cr = sum((ln.credit for ln in clean), Decimal("0"))
    if dr != cr:
        raise InvalidInput(f"entry does not balance: debits {dr} vs credits {cr}")
    accounts = {
        code: (active, kind)
        for code, active, kind in ctx.session.execute(select(Account.code, Account.is_active, Account.type)).all()
    }
    unknown = {ln.account for ln in clean} - set(accounts)
    if unknown:
        raise InvalidInput(f"unknown accounts: {sorted(unknown)}")
    inactive = {ln.account for ln in clean if not accounts[ln.account][0]}
    if inactive:
        raise InvalidInput(f"inactive accounts: {sorted(inactive)}")
    check_cost_centres(
        ctx, [(ln.account, accounts[ln.account][1], ln.cost_centre) for ln in clean], reversal=reverses is not None
    )
    check_open(ctx, on)
    entry = JournalEntry(
        tenant_id=ctx.tenant_id,
        number=next_number(ctx, "journal", on),
        date=on,
        memo=memo,
        source_type=source_type,
        source_id=source_id,
        reverses_id=reverses,
        auto_reverse_on=auto_reverse_on,
        created_by=ctx.actor.key,
        created_at=ctx.now,
    )
    for i, ln in enumerate(clean, start=1):
        entry.lines.append(
            JournalLine(
                tenant_id=ctx.tenant_id,
                line_no=i,
                account_code=ln.account,
                debit=ln.debit,
                credit=ln.credit,
                party_type=ln.party_type,
                party_id=ln.party_id,
                note=ln.note[:200],
                cost_centre=ln.cost_centre or None,
            )
        )
    ctx.session.add(entry)
    ctx.session.flush()
    return entry


def reverse(ctx: Ctx, entry_id: uuid.UUID, *, on: date, memo: str) -> JournalEntry:
    original = ctx.session.get(JournalEntry, entry_id)
    if original is None:
        raise InvalidInput("entry to reverse not found")
    already = ctx.session.execute(
        select(func.count()).select_from(JournalEntry).where(JournalEntry.reverses_id == entry_id)
    ).scalar_one()
    if already:
        raise InvalidState(f"{original.number} is already reversed")
    lines = [
        Line(
            ln.account_code,
            debit=ln.credit,
            credit=ln.debit,
            party_type=ln.party_type,
            party_id=ln.party_id,
            note=ln.note,
            cost_centre=ln.cost_centre,
        )
        for ln in original.lines
    ]
    return post(
        ctx,
        on=on,
        memo=memo,
        lines=lines,
        source_type=original.source_type,
        source_id=original.source_id,
        reverses=original.id,
    )


def trial_balance(ctx: Ctx, as_of: date | None = None) -> dict[str, Any]:
    q = (
        select(JournalLine.account_code, func.sum(JournalLine.debit), func.sum(JournalLine.credit))
        .join(JournalEntry, JournalEntry.id == JournalLine.entry_id)
        .group_by(JournalLine.account_code)
    )
    if as_of:
        q = q.where(JournalEntry.date <= as_of)
    names = dict(ctx.session.execute(select(Account.code, Account.name)).all())
    types = dict(ctx.session.execute(select(Account.code, Account.type)).all())
    rows = []
    tdr = tcr = Decimal("0")
    for code, dr, cr in sorted(ctx.session.execute(q).all()):
        net = (dr or 0) - (cr or 0)
        rows.append(
            {
                "account": code,
                "name": names.get(code, code),
                "type": types.get(code),
                "debit": max(net, Decimal("0")),
                "credit": max(-net, Decimal("0")),
            }
        )
        tdr += max(net, Decimal("0"))
        tcr += max(-net, Decimal("0"))
    return {"rows": rows, "total_debit": tdr, "total_credit": tcr, "balanced": tdr == tcr}


def balances(
    ctx: Ctx,
    *,
    start: date | None = None,
    end: date | None = None,
    codes: list[str] | None = None,
    source_type: str | None = None,
) -> dict[str, Decimal]:
    """Net debit (debit minus credit) per account for lines dated in [start, end]."""
    q = (
        select(JournalLine.account_code, func.sum(JournalLine.debit - JournalLine.credit))
        .join(JournalEntry, JournalEntry.id == JournalLine.entry_id)
        .group_by(JournalLine.account_code)
    )
    if start is not None:
        q = q.where(JournalEntry.date >= start)
    if end is not None:
        q = q.where(JournalEntry.date <= end)
    if codes is not None:
        q = q.where(JournalLine.account_code.in_(codes))
    if source_type is not None:
        q = q.where(JournalEntry.source_type == source_type)
    return {code: (net or Decimal("0")) for code, net in ctx.session.execute(q).all()}
