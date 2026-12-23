"""Bank reconciliation: finding the book entry each bank line is, and the reconciliation
statement that explains the difference between the bank and the books."""

from __future__ import annotations

import datetime as dt
import re
import uuid
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from sqlalchemy import and_, exists, select
from sqlalchemy.orm import aliased

from ...kernel.context import Ctx
from ...kernel.errors import InvalidInput, NotFound
from ..ledger import service as gl
from ..ledger.models import Account, JournalEntry, JournalLine
from ..o2c.models import Payment, PaymentAllocation, SalesInvoice
from .models import BankLine, BankStatement

Z = Decimal("0")
BOOK_BEFORE = 10  # a book entry may be dated up to this many days before the bank line
BOOK_AFTER = 3  # or this many days after it (a receipt recorded once the bank shows it)


def bank_accounts(ctx: Ctx) -> list[Account]:
    """Asset accounts under the bank or cash mapping, and those mapped accounts themselves."""
    m = ctx.config.coa.mapping
    roots = {m[k] for k in ("bank", "cash") if k in m}
    accs = list(ctx.session.execute(select(Account).where(Account.type == "asset")).scalars())
    return [a for a in accs if a.code in roots or a.parent_code in roots]


def bank_account(ctx: Ctx, code: str | None) -> Account:
    code = code or ctx.config.coa.mapping.get("bank")
    for a in bank_accounts(ctx):
        if a.code == code:
            return a
    raise InvalidInput(f"account {code} is not a bank or cash account")


def statement(ctx: Ctx, sid: uuid.UUID) -> BankStatement:
    s = ctx.session.get(BankStatement, sid)
    if s is None:
        raise NotFound("bank statement not found")
    return s


def line(ctx: Ctx, lid: uuid.UUID, lock: bool = False) -> BankLine:
    q = select(BankLine).where(BankLine.id == lid)
    if lock:
        q = q.with_for_update()
    ln = ctx.session.execute(q).scalar_one_or_none()
    if ln is None:
        raise NotFound("bank line not found")
    return ln


@dataclass
class Candidate:
    journal_line_id: uuid.UUID
    entry_id: uuid.UUID
    number: str
    date: dt.date
    memo: str
    source_type: str | None
    days: int
    score: int

    def as_dict(self) -> dict[str, Any]:
        return {
            "journal_line_id": str(self.journal_line_id),
            "entry_id": str(self.entry_id),
            "number": self.number,
            "date": self.date,
            "memo": self.memo,
            "source_type": self.source_type,
            "days_apart": self.days,
        }


def _live_book_lines(ctx: Ctx, account: str):  # type: ignore[no-untyped-def]
    """Book lines on the account that are neither reversed nor reversals, and not yet matched."""
    rev = aliased(JournalEntry)
    return (
        select(JournalLine, JournalEntry)
        .join(JournalEntry, JournalEntry.id == JournalLine.entry_id)
        .where(
            JournalLine.account_code == account,
            JournalEntry.reverses_id.is_(None),
            ~exists().where(rev.reverses_id == JournalEntry.id),
            ~exists().where(and_(BankLine.journal_line_id == JournalLine.id, BankLine.status == "matched")),
        )
    )


def _tokens(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9]{5,}", text.lower()) if not t.isalpha() or len(t) >= 6}


def candidates(ctx: Ctx, bl: BankLine) -> list[Candidate]:
    side = JournalLine.debit if bl.money_in else JournalLine.credit
    q = _live_book_lines(ctx, bl.account_code).where(
        side == bl.amount,
        JournalEntry.date >= bl.date - dt.timedelta(days=BOOK_BEFORE),
        JournalEntry.date <= bl.date + dt.timedelta(days=BOOK_AFTER),
    )
    words = _tokens(f"{bl.narration} {bl.reference}")
    out = []
    for jl, je in ctx.session.execute(q).all():
        days = abs((je.date - bl.date).days)
        shared = len(words & _tokens(je.memo))
        out.append(Candidate(jl.id, je.id, je.number, je.date, je.memo, je.source_type, days, shared * 10 - days))
    return sorted(out, key=lambda c: (-c.score, c.days, c.number))


def best(cands: list[Candidate]) -> Candidate | None:
    """One clear candidate: the only one, or one that shares words with the bank line when
    no other does, or the only one on the same day."""
    if len(cands) == 1:
        return cands[0]
    if not cands:
        return None
    a, b = cands[0], cands[1]
    if a.score >= 10 and b.score < 10:
        return a
    if a.days == 0 and b.days > 0 and a.score >= b.score:
        return a
    return None


def named_in(bl: BankLine, invoices: list[SalesInvoice]) -> SalesInvoice | None:
    """The one invoice whose number is written in the bank line."""
    text = f"{bl.narration} {bl.reference}".upper()
    named = [i for i in invoices if re.search(rf"(?<![A-Z0-9]){re.escape(i.number.upper())}(?![0-9])", text)]
    return named[0] if len(named) == 1 else None


def for_another_invoice(ctx: Ctx, bl: BankLine, cands: list[Candidate]) -> list[Candidate]:
    """The candidates that are receipts used up on other invoices, when the bank line names one
    that is still unpaid. The same amount alone doesn't make them the same money."""
    if not bl.money_in or not cands:
        return []
    unpaid = list(
        ctx.session.execute(select(SalesInvoice).where(SalesInvoice.status.in_(("unpaid", "partly_paid")))).scalars()
    )
    invoice = named_in(bl, unpaid)
    if invoice is None:
        return []
    others = set(
        ctx.session.execute(
            select(Payment.journal_entry_id).where(
                Payment.journal_entry_id.in_([c.entry_id for c in cands]),
                Payment.unallocated == 0,
                ~exists().where(PaymentAllocation.payment_id == Payment.id, PaymentAllocation.invoice_id == invoice.id),
            )
        ).scalars()
    )
    return [c for c in cands if c.entry_id in others]


def clear_match(ctx: Ctx, bl: BankLine) -> Candidate | None:
    cands = candidates(ctx, bl)
    others = for_another_invoice(ctx, bl, cands)
    return best([c for c in cands if c not in others])


def match(ctx: Ctx, bl: BankLine, jl_id: uuid.UUID, how: str, note: str = "") -> JournalLine:
    row = ctx.session.execute(
        select(JournalLine, JournalEntry).join(JournalEntry).where(JournalLine.id == jl_id)
    ).first()
    if row is None:
        raise NotFound("book entry line not found")
    jl, je = row
    if jl.account_code != bl.account_code:
        raise InvalidInput(f"{je.number} is not on account {bl.account_code}")
    if (bl.money_in and jl.debit != bl.money_in) or (bl.money_out and jl.credit != bl.money_out):
        raise InvalidInput(f"{je.number} is not for the same amount on the same side as the bank line")
    taken = ctx.session.execute(
        select(BankLine.id).where(BankLine.journal_line_id == jl.id, BankLine.status == "matched", BankLine.id != bl.id)
    ).first()
    if taken:
        raise InvalidInput(f"{je.number} is already matched to another bank line")
    bl.status, bl.journal_line_id, bl.matched_how = "matched", jl.id, how
    bl.note = note
    bl.decided_by, bl.decided_at = ctx.actor.key, ctx.now
    ctx.session.flush()
    return jl


def settle(ctx: Ctx, line_id: uuid.UUID, je: JournalEntry) -> bool:
    """Tick off the bank line a new receipt came from. A line that was handled meanwhile, or an
    amount a person changed, leaves the line open for someone to look at."""
    bl = line(ctx, line_id, lock=True)
    if bl.status != "open":
        return False
    for jl in je.lines:
        if jl.account_code == bl.account_code and jl.debit > 0 and jl.debit == bl.money_in:
            match(ctx, bl, jl.id, "auto")
            return True
    return False


def auto_match(ctx: Ctx, s: BankStatement) -> list[tuple[BankLine, Candidate]]:
    done = []
    for bl in s.lines:
        if bl.status != "open":
            continue
        c = clear_match(ctx, bl)
        if c is not None:
            match(ctx, bl, c.journal_line_id, "auto")
            done.append((bl, c))
    return done


def reconciliation(ctx: Ctx, s: BankStatement) -> dict[str, Any]:
    """The bank reconciliation statement at the statement's last date."""
    book = gl.balances(ctx, end=s.to_date, codes=[s.account_code]).get(s.account_code, Z)
    bank_only_in = sum((ln.money_in for ln in s.lines if ln.status == "open"), Z)
    bank_only_out = sum((ln.money_out for ln in s.lines if ln.status == "open"), Z)
    unmatched_book = ctx.session.execute(
        _live_book_lines(ctx, s.account_code)
        .where(JournalEntry.date >= s.from_date, JournalEntry.date <= s.to_date)
        .order_by(JournalEntry.date, JournalEntry.number)
    ).all()
    book_in = sum((jl.debit for jl, _ in unmatched_book), Z)
    book_out = sum((jl.credit for jl, _ in unmatched_book), Z)
    expected = book + bank_only_in - bank_only_out - book_in + book_out
    diff = (s.closing_balance - expected) if s.closing_balance is not None else None
    return {
        "as_of": s.to_date,
        "book_balance": book,
        "bank_balance": s.closing_balance,
        "in_bank_not_in_books": {"in": bank_only_in, "out": bank_only_out},
        "in_books_not_in_bank": {"in": book_in, "out": book_out},
        "book_entries_not_in_bank": [
            {
                "journal_line_id": str(jl.id),
                "number": je.number,
                "date": je.date,
                "memo": je.memo,
                "in": jl.debit,
                "out": jl.credit,
            }
            for jl, je in unmatched_book[:200]
        ],
        "difference": diff,
        "reconciled": diff == 0 and not any(ln.status == "open" for ln in s.lines),
    }
