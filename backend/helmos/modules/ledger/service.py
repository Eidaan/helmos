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
from .models import Account, JournalEntry, JournalLine

CENT = Decimal("0.01")


@dataclass(frozen=True)
class Line:
    account: str
    debit: Decimal = Decimal("0")
    credit: Decimal = Decimal("0")
    party_type: str | None = None
    party_id: uuid.UUID | None = None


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


def post(
    ctx: Ctx,
    *,
    on: date,
    memo: str,
    lines: list[Line],
    source_type: str | None = None,
    source_id: str | None = None,
    reverses: uuid.UUID | None = None,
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
    known = set(ctx.session.execute(select(Account.code)).scalars())
    unknown = {ln.account for ln in clean} - known
    if unknown:
        raise InvalidInput(f"unknown accounts: {sorted(unknown)}")
    entry = JournalEntry(
        tenant_id=ctx.tenant_id,
        number=next_number(ctx, "journal", on),
        date=on,
        memo=memo,
        source_type=source_type,
        source_id=source_id,
        reverses_id=reverses,
        created_by=ctx.actor.key,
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
        Line(ln.account_code, debit=ln.credit, credit=ln.debit, party_type=ln.party_type, party_id=ln.party_id)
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
