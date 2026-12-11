"""Connector reads: bank statements, their lines and matches, the reconciliation, and a
Tally preview."""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select

from ...kernel.context import Ctx
from ..ledger.models import JournalEntry, JournalLine
from . import commands as C
from . import service as bs
from .models import BankLine, BankStatement, ImportRun

Z = Decimal("0")


def accounts(ctx: Ctx) -> list[dict[str, Any]]:
    out = []
    for a in bs.bank_accounts(ctx):
        last = ctx.session.execute(
            select(BankStatement)
            .where(BankStatement.account_code == a.code)
            .order_by(BankStatement.to_date.desc())
            .limit(1)
        ).scalar_one_or_none()
        open_lines = ctx.session.execute(
            select(func.count()).where(BankLine.account_code == a.code, BankLine.status == "open")
        ).scalar_one()
        out.append(
            {
                "code": a.code,
                "name": a.name,
                "last_statement_to": last.to_date if last else None,
                "last_closing_balance": last.closing_balance if last else None,
                "open_lines": open_lines,
            }
        )
    return out


def _counts(ctx: Ctx, ids: list[uuid.UUID]) -> dict[uuid.UUID, dict[str, int]]:
    rows = ctx.session.execute(
        select(BankLine.statement_id, BankLine.status, func.count())
        .where(BankLine.statement_id.in_(ids))
        .group_by(BankLine.statement_id, BankLine.status)
    ).all()
    out: dict[uuid.UUID, dict[str, int]] = {}
    for sid, status, n in rows:
        out.setdefault(sid, {})[status] = n
    return out


def list_statements(ctx: Ctx, account: str | None = None) -> list[dict[str, Any]]:
    q = select(BankStatement).order_by(BankStatement.to_date.desc(), BankStatement.created_at.desc()).limit(200)
    if account:
        q = q.where(BankStatement.account_code == account)
    sts = list(ctx.session.execute(q).scalars())
    counts = _counts(ctx, [s.id for s in sts])
    return [
        {
            "id": str(s.id),
            "account": s.account_code,
            "filename": s.filename,
            "from": s.from_date,
            "to": s.to_date,
            "closing_balance": s.closing_balance,
            "money_in": s.total_in,
            "money_out": s.total_out,
            "lines": sum(counts.get(s.id, {}).values()),
            "open": counts.get(s.id, {}).get("open", 0),
            "matched": counts.get(s.id, {}).get("matched", 0),
            "ignored": counts.get(s.id, {}).get("ignored", 0),
            "balance_breaks": s.balance_breaks,
            "imported_at": s.created_at,
        }
        for s in sts
    ]


def statement_detail(ctx: Ctx, sid: uuid.UUID, *, suggest: bool = True) -> dict[str, Any]:
    s = bs.statement(ctx, sid)
    jl_ids = [ln.journal_line_id for ln in s.lines if ln.journal_line_id]
    entries = {}
    if jl_ids:
        for jl, je in ctx.session.execute(
            select(JournalLine, JournalEntry).join(JournalEntry).where(JournalLine.id.in_(jl_ids))
        ).all():
            entries[jl.id] = {"entry_id": str(je.id), "number": je.number, "date": je.date, "memo": je.memo}
    lines = []
    for ln in s.lines:
        row: dict[str, Any] = {
            "id": str(ln.id),
            "line_no": ln.line_no,
            "date": ln.date,
            "narration": ln.narration,
            "reference": ln.reference,
            "in": ln.money_in,
            "out": ln.money_out,
            "balance": ln.balance,
            "status": ln.status,
            "matched_how": ln.matched_how,
            "note": ln.note,
            "entry": entries.get(ln.journal_line_id) if ln.journal_line_id else None,
        }
        if suggest and ln.status == "open":
            row["candidates"] = [c.as_dict() for c in bs.candidates(ctx, ln)[:5]]
        lines.append(row)
    return {
        "id": str(s.id),
        "account": s.account_code,
        "filename": s.filename,
        "from": s.from_date,
        "to": s.to_date,
        "opening_balance": s.opening_balance,
        "closing_balance": s.closing_balance,
        "money_in": s.total_in,
        "money_out": s.total_out,
        "balance_breaks": s.balance_breaks,
        "lines": lines,
        "reconciliation": bs.reconciliation(ctx, s),
    }


def tally_preview(ctx: Ctx, content: str, accounts: dict[str, str] | None = None) -> dict[str, Any]:
    plan = C.tally_plan(ctx, C.parse_tally(content), accounts)
    return {**plan, "customers": plan["customers"][:500], "items": plan["items"][:500]}


def imports(ctx: Ctx) -> list[dict[str, Any]]:
    rows = ctx.session.execute(select(ImportRun).order_by(ImportRun.created_at.desc()).limit(100)).scalars()
    return [
        {
            "id": str(r.id),
            "kind": r.kind,
            "filename": r.filename,
            "summary": r.summary,
            "at": r.created_at,
            "by": r.imported_by,
        }
        for r in rows
    ]
