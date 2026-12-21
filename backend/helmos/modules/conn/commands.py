"""Connector commands.

Bank statements are imported as data and matched to the books; nothing here posts to the
ledger except a Tally opening-balance journal, which goes through ``gl.post_journal`` and
its approval rules like any other journal. Receipts and charges a bank line shows but the
books do not are recorded with the ordinary commands (``o2c.record_payment``,
``gl.post_journal``) and then matched.
"""

from __future__ import annotations

import hashlib
from collections import defaultdict
from decimal import Decimal
from typing import Any

from pydantic import ValidationError
from sqlalchemy import func, select

from ...kernel import commands as bus
from ...kernel.commands import command
from ...kernel.context import Ctx
from ...kernel.errors import InvalidInput, InvalidState
from ...kernel.money import inr
from ..o2c import commands as o2c
from ..o2c import schemas as OS
from ..o2c.models import Customer, Item
from . import bank, tally
from . import schemas as S
from . import service as bs
from .models import BankLine, BankStatement, ImportRun

Z = Decimal("0")


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _seen_file(ctx: Ctx, kind: str, sha: str) -> None:
    run = ctx.session.execute(
        select(ImportRun).where(ImportRun.kind == kind, ImportRun.sha256 == sha)
    ).scalar_one_or_none()
    if run is not None:
        raise InvalidState(f"this file was already imported on {run.created_at:%d %b %Y} as {run.filename}")


def _run(ctx: Ctx, kind: str, filename: str, sha: str, summary: dict[str, Any]) -> None:
    ctx.session.add(
        ImportRun(
            tenant_id=ctx.tenant_id,
            kind=kind,
            filename=filename,
            sha256=sha,
            summary=summary,
            imported_by=ctx.actor.key,
        )
    )


# ------------------------------------------------------------------ bank statements


@command("conn.import_bank_statement", stage="draft", doc_type="bank_statement")
def import_bank_statement(ctx: Ctx, inp: S.ImportBankStatement) -> dict[str, Any]:
    """Import a bank statement CSV for a bank account. Posts nothing; lines are then matched
    to the books."""
    acc = bs.bank_account(ctx, inp.account)
    sha = _sha(inp.content)
    _seen_file(ctx, "bank_statement", sha)
    try:
        parsed = bank.parse_csv(inp.content, date_order=inp.date_order)
    except bank.StatementError as exc:
        raise InvalidInput(str(exc)) from exc
    known = set(
        ctx.session.execute(
            select(BankLine.fingerprint).where(
                BankLine.account_code == acc.code, BankLine.fingerprint.in_([ln.fingerprint for ln in parsed.lines])
            )
        ).scalars()
    )
    new = [ln for ln in parsed.lines if ln.fingerprint not in known]
    if not new:
        raise InvalidState("every line in this statement is already imported")
    st = BankStatement(
        tenant_id=ctx.tenant_id,
        account_code=acc.code,
        filename=inp.filename,
        from_date=parsed.lines[0].date,
        to_date=parsed.lines[-1].date,
        opening_balance=parsed.opening_balance,
        closing_balance=parsed.closing_balance,
        total_in=sum((ln.money_in for ln in new), Z),
        total_out=sum((ln.money_out for ln in new), Z),
        balance_breaks=len(parsed.balance_breaks),
        imported_by=ctx.actor.key,
    )
    ctx.session.add(st)
    ctx.session.flush()
    for n, ln in enumerate(new, 1):
        ctx.session.add(
            BankLine(
                tenant_id=ctx.tenant_id,
                statement_id=st.id,
                account_code=acc.code,
                line_no=n,
                date=ln.date,
                narration=ln.narration,
                reference=ln.reference,
                money_in=ln.money_in,
                money_out=ln.money_out,
                balance=ln.balance,
                fingerprint=ln.fingerprint,
            )
        )
    summary = {"lines": len(new), "skipped": len(parsed.lines) - len(new), "breaks": len(parsed.balance_breaks)}
    _run(ctx, "bank_statement", inp.filename, sha, summary)
    ctx.session.flush()
    return {
        "id": str(st.id),
        "account": acc.code,
        "from": st.from_date,
        "to": st.to_date,
        "lines": len(new),
        "already_imported": len(parsed.lines) - len(new),
        "money_in": st.total_in,
        "money_out": st.total_out,
        "closing_balance": st.closing_balance,
        "balance_breaks": parsed.balance_breaks[:20],
        "columns": parsed.columns,
    }


@command("conn.auto_match_bank", stage="draft", doc_type="bank_statement")
def auto_match_bank(ctx: Ctx, inp: S.StatementRef) -> dict[str, Any]:
    """Match each open bank line that has one clear book entry: same account, same amount on
    the same side, dated close to the bank line and not matched elsewhere."""
    st = bs.statement(ctx, inp.statement_id)
    done = bs.auto_match(ctx, st)
    left = sum(1 for ln in st.lines if ln.status == "open")
    return {
        "id": str(st.id),
        "matched": len(done),
        "open": left,
        "matches": [{"line": bl.line_no, "entry": c.number} for bl, c in done[:50]],
    }


def _line_title(verb: str):  # type: ignore[no-untyped-def]
    def title(ctx: Ctx, inp: Any) -> str:
        bl = ctx.session.get(BankLine, inp.line_id)
        if bl is None:
            return f"{verb} a bank line"
        return f"{verb} bank line of {bl.date:%d %b} for {inr(bl.amount)}"

    return title


@command("conn.match_bank_line", stage="commit", doc_type="bank_line", title=_line_title("Match"))
def match_bank_line(ctx: Ctx, inp: S.MatchBankLine) -> dict[str, Any]:
    """Say which book entry a bank line is."""
    bl = bs.line(ctx, inp.line_id, lock=True)
    if bl.status != "open":
        raise InvalidState(f"this line is already {bl.status}; reopen it first")
    bs.match(ctx, bl, inp.journal_line_id, "manual", inp.note)
    return {"id": str(bl.id), "status": bl.status}


@command("conn.unmatch_bank_line", stage="commit", doc_type="bank_line", title=_line_title("Reopen"))
def unmatch_bank_line(ctx: Ctx, inp: S.UnmatchBankLine) -> dict[str, Any]:
    """Put a matched or ignored bank line back to open."""
    bl = bs.line(ctx, inp.line_id, lock=True)
    if bl.status == "open":
        raise InvalidState("this line is already open")
    bl.status, bl.journal_line_id, bl.matched_how = "open", None, None
    bl.note = inp.reason
    bl.decided_by, bl.decided_at = ctx.actor.key, ctx.now
    return {"id": str(bl.id), "status": bl.status}


@command("conn.ignore_bank_line", stage="commit", doc_type="bank_line", title=_line_title("Ignore"))
def ignore_bank_line(ctx: Ctx, inp: S.IgnoreBankLine) -> dict[str, Any]:
    """Leave a bank line out of the reconciliation, with a reason (a bounced cheque and its
    reversal on the same statement, for example)."""
    bl = bs.line(ctx, inp.line_id, lock=True)
    if bl.status != "open":
        raise InvalidState(f"this line is already {bl.status}")
    bl.status, bl.note = "ignored", inp.reason
    bl.decided_by, bl.decided_at = ctx.actor.key, ctx.now
    return {"id": str(bl.id), "status": bl.status}


# ------------------------------------------------------------------ Tally


SKIPPED = {
    "debtors": "customer balances come in as open invoices, not a journal",
    "creditors": "supplier balances come in with purchasing",
    "taxes": "GST balances are settled in the GST returns",
    "stock": "opening stock comes from the stock items",
}


def _suggest(ctx: Ctx, primary: str | None) -> str | None:
    m = ctx.config.coa.mapping
    key = {
        "bank": "bank",
        "cash": "cash",
        "capital": "capital",
        "reserves": "retained_earnings",
        "suspense": "suspense",
    }
    if primary in key:
        return m.get(key[primary])
    if primary == "fixed_assets":
        from ..ledger.models import Account

        acc = ctx.session.execute(
            select(Account.code).where(Account.type == "asset", func.lower(Account.name).like("%plant and equipment%"))
        ).scalar_one_or_none()
        return acc
    return None


def tally_plan(ctx: Ctx, masters: tally.TallyMasters, accounts: dict[str, str] | None = None) -> dict[str, Any]:
    """What an import would do, without doing it."""
    accounts = accounts or {}
    names = {n.lower() for n in ctx.session.execute(select(Customer.name)).scalars()}
    gstins = set(ctx.session.execute(select(Customer.gstin).where(Customer.gstin.is_not(None))).scalars())
    customers = []
    for lg in masters.ledgers:
        if lg.primary != "debtors":
            continue
        exists = lg.name.lower() in names or (lg.gstin is not None and lg.gstin in gstins)
        problem = None if lg.state_code else "no GSTIN or state, so the GST state is unknown"
        customers.append(
            {
                "name": lg.name,
                "gstin": lg.gstin,
                "state_code": lg.state_code,
                "email": lg.email,
                "address": lg.address,
                "aliases": lg.aliases,
                "opening": lg.opening,
                "exists": exists,
                "problem": problem,
            }
        )
    skus = set(ctx.session.execute(select(Item.sku)).scalars())
    item_names = {n.lower() for n in ctx.session.execute(select(Item.name)).scalars()}
    items = []
    for it in masters.items:
        problem = None
        if not it.hsn:
            problem = "no HSN code"
        elif it.gst_rate is None:
            problem = "no GST rate"
        items.append(
            {
                "name": it.name,
                "sku": it.sku,
                "unit": it.unit,
                "hsn": it.hsn,
                "gst_rate": it.gst_rate,
                "opening_qty": it.opening_qty,
                "opening_rate": it.opening_rate,
                "opening_value": it.opening_value,
                "exists": it.sku in skus or it.name.lower() in item_names,
                "problem": problem,
            }
        )
    from ..gl.commands import controlled
    from ..ledger.models import Account

    codes = set(ctx.session.execute(select(Account.code)).scalars())
    kept = controlled(ctx)
    ledgers, lines, needs = [], defaultdict(lambda: Z), []
    for lg in masters.ledgers:
        if lg.opening == 0:
            continue
        row: dict[str, Any] = {"name": lg.name, "group": lg.group, "primary": lg.primary, "opening": lg.opening}
        if lg.primary in SKIPPED:
            row["left_out"] = SKIPPED[lg.primary]
        else:
            code = accounts.get(lg.name) or _suggest(ctx, lg.primary)
            row["account"] = code
            if code is None:
                needs.append(lg.name)
            elif code not in codes:
                row["problem"] = f"account {code} does not exist"
                needs.append(lg.name)
            elif code in kept:
                row["problem"] = f"account {code} is kept by {kept[code]}"
                needs.append(lg.name)
            else:
                lines[code] += lg.opening
        ledgers.append(row)
    journal = [
        {"account": code, "debit": amt if amt > 0 else Z, "credit": -amt if amt < 0 else Z}
        for code, amt in sorted(lines.items())
        if amt != 0
    ]
    net = sum(lines.values(), Z)
    ob = ctx.config.coa.mapping.get("opening_balance")
    if journal and net != 0 and ob:
        journal.append({"account": ob, "debit": -net if net < 0 else Z, "credit": net if net > 0 else Z})
    return {
        "customers": customers,
        "items": items,
        "ledgers": ledgers,
        "opening_journal": journal,
        "ledgers_needing_an_account": needs,
        "warnings": masters.warnings,
        "counts": {
            "customers_new": sum(1 for c in customers if not c["exists"] and not c["problem"]),
            "items_new": sum(1 for i in items if not i["exists"] and not i["problem"]),
            "groups": len(masters.groups),
            "ledgers": len(masters.ledgers),
        },
    }


def parse_tally(content: str) -> tally.TallyMasters:
    try:
        return tally.parse_xml(content)
    except tally.TallyError as exc:
        raise InvalidInput(str(exc)) from exc


def _err(exc: Exception) -> str:
    if isinstance(exc, ValidationError):
        e = exc.errors(include_url=False)[0]
        return str(e.get("msg", exc)).removeprefix("Value error, ")
    return str(exc)


@command("conn.import_tally", stage="commit", doc_type="import")
def import_tally(ctx: Ctx, inp: S.TallyImport) -> dict[str, Any]:
    """Bring customers, stock items, opening stock and opening balances in from a Tally
    masters export."""
    sha = _sha(inp.content)
    _seen_file(ctx, "tally", sha)
    masters = parse_tally(inp.content)
    plan = tally_plan(ctx, masters, inp.accounts)
    if (inp.opening_stock or inp.opening_balances) and inp.opening_date is None:
        raise InvalidInput("give the opening date for opening stock and balances")
    if inp.opening_balances and plan["ledgers_needing_an_account"]:
        raise InvalidInput(
            "choose an account for these ledgers first: " + ", ".join(plan["ledgers_needing_an_account"][:10])
        )
    if inp.opening_stock and not ctx.config.inventory.enabled:
        raise InvalidInput("inventory is off, so there is no opening stock to bring in")
    out: dict[str, Any] = {"customers": 0, "items": 0, "skipped": [], "opening_stock": None, "opening_journal": None}
    if inp.customers:
        for c in plan["customers"]:
            if c["exists"] or c["problem"]:
                if c["problem"]:
                    out["skipped"].append(f"{c['name']}: {c['problem']}")
                continue
            try:
                with ctx.session.begin_nested():
                    o2c.create_customer(
                        ctx,
                        OS.CreateCustomer(
                            name=c["name"][:200],
                            gstin=c["gstin"],
                            state_code=None if c["gstin"] else c["state_code"],
                            email=c["email"],
                            billing_address=c["address"],
                            aliases=c["aliases"],
                        ),
                    )
                out["customers"] += 1
            except (ValidationError, InvalidInput, InvalidState) as exc:
                out["skipped"].append(f"{c['name']}: {_err(exc)}")
    if inp.items:
        for i in plan["items"]:
            if i["exists"] or i["problem"]:
                if i["problem"]:
                    out["skipped"].append(f"{i['name']}: {i['problem']}")
                continue
            try:
                with ctx.session.begin_nested():
                    o2c.create_item(
                        ctx,
                        OS.CreateItem(
                            sku=i["sku"],
                            name=i["name"][:200],
                            hsn=i["hsn"],
                            uom=i["unit"],
                            rate=Z,
                            gst_rate=i["gst_rate"],
                        ),
                    )
                out["items"] += 1
            except (ValidationError, InvalidInput, InvalidState) as exc:
                out["skipped"].append(f"{i['name']}: {_err(exc)}")
    if inp.opening_stock:
        from ..inv import commands as inv
        from ..inv import schemas as IS

        stock = [
            i for i in plan["items"] if i["opening_qty"] > 0 and i["opening_rate"] is not None and not i["problem"]
        ]
        if stock:
            entry = inv.create_stock_entry(
                ctx,
                IS.CreateStockEntry(
                    kind="receipt",
                    purpose="opening",
                    date=inp.opening_date,
                    warehouse=inp.warehouse or ctx.config.inventory.default_warehouse,
                    reference=f"Tally {inp.filename}"[:80],
                    lines=[
                        IS.EntryLineIn(sku=i["sku"], qty=i["opening_qty"], rate=i["opening_rate"]) for i in stock[:200]
                    ],
                ),
            )
            out["opening_stock"] = {
                "entry_id": entry["id"],
                "number": entry.get("number"),
                "lines": min(len(stock), 200),
            }
            if len(stock) > 200:
                out["skipped"].append(f"{len(stock) - 200} more opening stock lines; import them in a second entry")
    if inp.opening_balances and plan["opening_journal"]:
        res = bus.execute(
            ctx,
            "gl.post_journal",
            {
                "date": inp.opening_date.isoformat(),  # type: ignore[union-attr]
                "memo": f"Opening balances from Tally ({inp.filename})"[:500],
                "lines": [{k: str(v) for k, v in ln.items()} for ln in plan["opening_journal"]],
            },
        )
        out["opening_journal"] = {
            "status": res.status,
            "number": (res.result or {}).get("number"),
            "inbox_item_id": res.inbox_item_id,
        }
    _run(
        ctx,
        "tally",
        inp.filename,
        sha,
        {k: out[k] for k in ("customers", "items")} | {"skipped": len(out["skipped"])},
    )
    ctx.session.flush()
    return {**out, "skipped": out["skipped"][:100], "warnings": plan["warnings"][:50]}
