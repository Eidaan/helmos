"""Controlling: cost and profit centres, and yearly budgets read against actuals.

Rules:

* A cost centre goes on income and expense lines only; balance sheet accounts belong to the
  company as a whole. The ledger checks this on every posting, whoever posts.
* Centres are switched off, never deleted, once anything has posted to them. A centre with
  active children cannot be switched off.
* A budget covers one financial year. For each account it is set either for the whole company
  (no centre) or per centre, never both, so actuals are never counted twice.
* The preparer of a budget cannot approve it. Changing an approved budget saves a new draft
  version; the approved one stays in force until the new one is approved.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import date, timedelta
from decimal import ROUND_DOWN, Decimal
from typing import Any

from sqlalchemy import extract, func, select

from ...kernel.commands import command
from ...kernel.config import CompanyConfig
from ...kernel.context import Ctx
from ...kernel.errors import InvalidInput, InvalidState, NotFound
from ...kernel.money import inr
from ...kernel.numbering import fiscal_year
from ...kernel.text import count
from ..ledger import service as gl
from ..ledger.models import Account, CostCentre, JournalEntry, JournalLine
from . import schemas as S
from .commands import controlled
from .models import Budget, BudgetLine

Z = Decimal("0")
CENT = Decimal("0.01")
UNASSIGNED = ""


# ------------------------------------------------------------------ helpers


def seed_cost_centres(ctx: Ctx, config: CompanyConfig) -> int:
    """Create the pack's starting cost centres that the company does not have yet."""
    if not config.controlling.enabled:
        return 0
    have = set(ctx.session.execute(select(CostCentre.code)).scalars())
    n = 0
    for c in config.controlling.cost_centres:
        if c.code not in have:
            ctx.session.add(
                CostCentre(
                    tenant_id=ctx.tenant_id,
                    code=c.code,
                    name=c.name,
                    kind=c.kind,
                    parent_code=c.parent,
                    created_at=ctx.now,
                )
            )
            n += 1
    ctx.session.flush()
    return n


def ensure_cost_centres(ctx: Ctx) -> None:
    """Companies set up before controlling existed get the pack's centres on first use."""
    if ctx.config.controlling.enabled and not ctx.session.execute(select(CostCentre.id).limit(1)).first():
        seed_cost_centres(ctx, ctx.config)


def fy_bounds(ctx: Ctx, d: date) -> tuple[date, date]:
    """First and last day of the financial year that ``d`` falls in."""
    m = ctx.config.company.fiscal_year_start_month
    a, b = fiscal_year(d, m)
    start = date(a, m, 1)
    end = date(b, m, 1) if m != 1 else date(a + 1, 1, 1)
    return start, end - timedelta(days=1)


def fy_label(start: date) -> str:
    if start.month == 1:
        return str(start.year)
    return f"{start.year}-{(start.year + 1) % 100:02d}"


def month_index(fy_start: date, d: date) -> int:
    """0 for the year's first month, 11 for its last."""
    return (d.year - fy_start.year) * 12 + d.month - fy_start.month


def month_starts(fy_start: date) -> list[date]:
    out = []
    y, m = fy_start.year, fy_start.month
    for _ in range(12):
        out.append(date(y, m, 1))
        m += 1
        if m == 13:
            y, m = y + 1, 1
    return out


def spread(annual: Decimal) -> list[Decimal]:
    """An annual amount over twelve months in whole paise; the last month takes the rounding."""
    each = (annual / 12).quantize(CENT, ROUND_DOWN)
    return [each] * 11 + [annual - each * 11]


def _centre(ctx: Ctx, code: str) -> CostCentre:
    cc = ctx.session.execute(select(CostCentre).where(CostCentre.code == code)).scalar_one_or_none()
    if cc is None:
        raise NotFound(f"cost centre {code} not found")
    return cc


def _enabled(ctx: Ctx) -> None:
    if not ctx.config.controlling.enabled:
        raise InvalidState("cost centres and budgets are switched off for this company")


def pnl_accounts(ctx: Ctx) -> dict[str, tuple[str, str, bool]]:
    """Income and expense accounts: code -> (name, type, active)."""
    return {
        code: (name, kind, active)
        for code, name, kind, active in ctx.session.execute(
            select(Account.code, Account.name, Account.type, Account.is_active).where(Account.type.in_(gl.PNL_TYPES))
        ).all()
    }


def natural(kind: str, debit: Decimal, credit: Decimal) -> Decimal:
    """An income or expense amount the way people read it: income as credit less debit, expense
    as debit less credit."""
    return (credit - debit) if kind == "income" else (debit - credit)


def actuals(ctx: Ctx, start: date, end: date) -> dict[tuple[str, str, int, int], Decimal]:
    """Income and expense per (account, centre or '', year, month), in natural sign."""
    kinds = {code: kind for code, (_, kind, _) in pnl_accounts(ctx).items()}
    rows = ctx.session.execute(
        select(
            JournalLine.account_code,
            JournalLine.cost_centre,
            extract("year", JournalEntry.date),
            extract("month", JournalEntry.date),
            func.sum(JournalLine.debit),
            func.sum(JournalLine.credit),
        )
        .join(JournalEntry, JournalEntry.id == JournalLine.entry_id)
        .where(JournalEntry.date >= start, JournalEntry.date <= end, JournalLine.account_code.in_(list(kinds)))
        .group_by(
            JournalLine.account_code,
            JournalLine.cost_centre,
            extract("year", JournalEntry.date),
            extract("month", JournalEntry.date),
        )
    ).all()
    out: dict[tuple[str, str, int, int], Decimal] = {}
    for code, cc, y, mth, dr, cr in rows:
        out[(code, cc or UNASSIGNED, int(y), int(mth))] = natural(kinds[code], dr or Z, cr or Z)
    return out


# ------------------------------------------------------------------ cost centres


@command(
    "gl.create_cost_centre",
    stage="commit",
    doc_type="cost_centre",
    title=lambda ctx, inp: f"New cost centre: {inp.code} {inp.name}",
)
def create_cost_centre(ctx: Ctx, inp: S.CreateCostCentre) -> dict[str, Any]:
    """Add a cost centre (a department that spends) or a profit centre (a line of business)."""
    _enabled(ctx)
    ensure_cost_centres(ctx)
    if ctx.session.execute(select(CostCentre.id).where(CostCentre.code == inp.code)).first():
        raise InvalidInput(f"cost centre {inp.code} already exists")
    if inp.parent:
        parent = _centre(ctx, inp.parent)
        if not parent.is_active:
            raise InvalidState(f"{inp.parent} is switched off")
    cc = CostCentre(
        tenant_id=ctx.tenant_id,
        code=inp.code,
        name=inp.name,
        kind=inp.kind,
        parent_code=inp.parent,
        manager=inp.manager,
        created_at=ctx.now,
    )
    ctx.session.add(cc)
    ctx.session.flush()
    return {"id": str(cc.id), "code": cc.code, "name": cc.name, "kind": cc.kind, "parent": cc.parent_code}


@command(
    "gl.update_cost_centre",
    stage="commit",
    doc_type="cost_centre",
    title=lambda ctx, inp: f"Change cost centre {inp.code}",
)
def update_cost_centre(ctx: Ctx, inp: S.UpdateCostCentre) -> dict[str, Any]:
    """Rename a centre, change its manager or parent, or switch it off or on."""
    _enabled(ctx)
    cc = _centre(ctx, inp.code)
    if inp.name is not None:
        cc.name = inp.name
    if inp.manager is not None:
        cc.manager = inp.manager
    if inp.parent is not None:
        new = inp.parent or None
        if new is not None:
            if new == cc.code:
                raise InvalidInput("a centre cannot roll up to itself")
            parents = dict(ctx.session.execute(select(CostCentre.code, CostCentre.parent_code)).all())
            if new not in parents:
                raise NotFound(f"cost centre {new} not found")
            walk = new
            while walk is not None:
                if walk == cc.code:
                    raise InvalidInput(f"{new} rolls up to {cc.code} already, so it cannot be its parent")
                walk = parents.get(walk)
        cc.parent_code = new
    if inp.is_active is False and cc.is_active:
        children = ctx.session.execute(
            select(func.count()).select_from(CostCentre).where(CostCentre.parent_code == cc.code, CostCentre.is_active)
        ).scalar_one()
        if children:
            raise InvalidState(f"{cc.code} still has {count(children, 'active centre')} under it")
    if inp.is_active is not None:
        cc.is_active = inp.is_active
    ctx.session.flush()
    return {
        "code": cc.code,
        "name": cc.name,
        "manager": cc.manager,
        "parent": cc.parent_code,
        "is_active": cc.is_active,
    }


# ------------------------------------------------------------------ budgets


def _budget_total(inp: S.SaveBudget) -> Decimal:
    return sum((ln.annual if ln.annual is not None else sum(ln.months or [], Z) for ln in inp.lines), Z)


@command(
    "gl.save_budget",
    stage="commit",
    doc_type="budget",
    amount=lambda ctx, inp: _budget_total(inp),
    title=lambda ctx, inp: f"Budget for FY {fy_label(inp.fy_start)} ({inr(_budget_total(inp))})",
)
def save_budget(ctx: Ctx, inp: S.SaveBudget) -> dict[str, Any]:
    """Save a year's budget as a draft: amounts per account, for the company or per cost centre."""
    _enabled(ctx)
    ensure_cost_centres(ctx)
    start, _ = fy_bounds(ctx, inp.fy_start)
    if start != inp.fy_start:
        raise InvalidInput(f"a financial year starts on {start:%d %b %Y}, not {inp.fy_start:%d %b %Y}")
    accounts = pnl_accounts(ctx)
    keepers = controlled(ctx)
    centres = dict(ctx.session.execute(select(CostCentre.code, CostCentre.is_active)).all())
    seen: set[tuple[str, str | None]] = set()
    whole: set[str] = set()
    split: set[str] = set()
    for ln in inp.lines:
        if ln.account not in accounts:
            raise InvalidInput(f"budgets are set on income and expense accounts; {ln.account} is not one")
        if not accounts[ln.account][2]:
            raise InvalidInput(f"account {ln.account} is switched off")
        if ln.account in keepers:
            raise InvalidInput(f"account {ln.account} is kept by {keepers[ln.account]}")
        if ln.cost_centre is not None:
            if ln.cost_centre not in centres:
                raise InvalidInput(f"unknown cost centre {ln.cost_centre}")
            if not centres[ln.cost_centre]:
                raise InvalidInput(f"cost centre {ln.cost_centre} is switched off")
        key = (ln.account, ln.cost_centre)
        if key in seen:
            where = f"for {ln.cost_centre}" if ln.cost_centre else "for the whole company"
            raise InvalidInput(f"account {ln.account} is budgeted twice {where}")
        seen.add(key)
        (split if ln.cost_centre else whole).add(ln.account)
    both = sorted(whole & split)
    if both:
        raise InvalidInput(
            f"account {both[0]} is budgeted both for the whole company and per cost centre; choose one, "
            "or actuals would be counted twice"
        )
    rows = ctx.session.execute(select(Budget).where(Budget.fy_start == start).order_by(Budget.version.desc())).scalars()
    versions = list(rows)
    draft = next((b for b in versions if b.status == "draft"), None)
    if draft is None:
        draft = Budget(
            tenant_id=ctx.tenant_id,
            fy_start=start,
            version=(versions[0].version + 1) if versions else 1,
            status="draft",
            prepared_by=ctx.actor.key,
            created_at=ctx.now,
        )
        ctx.session.add(draft)
    else:
        draft.lines.clear()
        draft.prepared_by = ctx.actor.key
        ctx.session.flush()
    draft.name = inp.name or f"Budget FY {fy_label(start)}"
    draft.notes = inp.notes
    total = Z
    for i, ln in enumerate(inp.lines, start=1):
        months = spread(ln.annual) if ln.annual is not None else list(ln.months or [])
        line_total = sum(months, Z)
        total += line_total
        draft.lines.append(
            BudgetLine(
                tenant_id=ctx.tenant_id,
                line_no=i,
                account_code=ln.account,
                cost_centre=ln.cost_centre,
                months=[str(m) for m in months],
                total=line_total,
            )
        )
    draft.total = total
    ctx.session.flush()
    in_force = next((b for b in versions if b.status == "approved"), None)
    return {
        "id": str(draft.id),
        "name": draft.name,
        "version": draft.version,
        "status": draft.status,
        "lines": len(inp.lines),
        "total": str(total),
        "in_force": in_force.version if in_force else None,
    }


def _approve_title(ctx: Ctx, inp: S.ApproveBudget) -> str:
    b = ctx.session.get(Budget, inp.id)
    return f"Approve {b.name} (version {b.version})" if b else "Approve a budget"


@command(
    "gl.approve_budget",
    stage="commit",
    doc_type="budget",
    amount=lambda ctx, inp: b.total if (b := ctx.session.get(Budget, inp.id)) else None,
    title=_approve_title,
)
def approve_budget(ctx: Ctx, inp: S.ApproveBudget) -> dict[str, Any]:
    """Approve a draft budget so actuals are read against it. Someone other than its preparer approves."""
    _enabled(ctx)
    b = ctx.session.get(Budget, inp.id)
    if b is None:
        raise NotFound("budget not found")
    if b.status != "draft":
        raise InvalidState(f"{b.name} version {b.version} is {b.status}; only a draft can be approved")
    if b.prepared_by == ctx.actor.key:
        raise InvalidState("the person who prepared a budget cannot approve it; ask another finance head")
    if not b.lines:
        raise InvalidState("an empty budget cannot be approved")
    old = ctx.session.execute(
        select(Budget).where(Budget.fy_start == b.fy_start, Budget.status == "approved")
    ).scalars()
    superseded = []
    for o in old:
        o.status = "superseded"
        superseded.append(o.version)
    b.status = "approved"
    b.approved_by = ctx.actor.key
    b.approved_at = ctx.now
    if inp.note:
        b.notes = (b.notes + "\n" if b.notes else "") + f"Approved: {inp.note}"
    ctx.session.flush()
    return {"id": str(b.id), "version": b.version, "status": b.status, "superseded": superseded}


# ------------------------------------------------------------------ reads


def list_cost_centres(ctx: Ctx, as_of: date | None = None) -> dict[str, Any]:
    """Every centre, with this year's income, expense and budget used to date."""
    ensure_cost_centres(ctx)
    as_of = as_of or ctx.today
    start, _ = fy_bounds(ctx, as_of)
    act = actuals(ctx, start, as_of)
    kinds = {code: kind for code, (_, kind, _) in pnl_accounts(ctx).items()}
    income: dict[str, Decimal] = defaultdict(lambda: Z)
    expense: dict[str, Decimal] = defaultdict(lambda: Z)
    lines: dict[str, int] = defaultdict(int)
    for (code, cc, _, _), amt in act.items():
        (income if kinds[code] == "income" else expense)[cc] += amt
    for cc, n in ctx.session.execute(
        select(JournalLine.cost_centre, func.count())
        .where(JournalLine.cost_centre.is_not(None))
        .group_by(JournalLine.cost_centre)
    ).all():
        lines[cc] = n
    budget = approved_budget(ctx, start)
    upto = month_index(start, as_of)
    spent_budget: dict[str, Decimal] = defaultdict(lambda: Z)
    # Spend on the lines the budget covers, so a cost budgeted for the whole company
    # (salaries, say) does not count against a centre's own budget.
    spent_on_budgeted: dict[str, Decimal] = defaultdict(lambda: Z)
    if budget is not None:
        for bl in budget.lines:
            if bl.cost_centre and kinds.get(bl.account_code) == "expense":
                spent_budget[bl.cost_centre] += sum((Decimal(m) for m in bl.months[: upto + 1]), Z)
                spent_on_budgeted[bl.cost_centre] += sum(
                    (amt for (a, cc, _, _), amt in act.items() if a == bl.account_code and cc == bl.cost_centre), Z
                )
    centres = list(ctx.session.execute(select(CostCentre).order_by(CostCentre.code)).scalars())
    parent_of = {c.code: c.parent_code for c in centres}

    def under(code: str) -> set[str]:
        """The centre and every centre that rolls up to it."""
        out = {code}
        grew = True
        while grew:
            more = {c for c, p in parent_of.items() if p in out} - out
            grew = bool(more)
            out |= more
        return out

    rows = []
    for c in centres:
        tree = under(c.code)
        rows.append(
            {
                "code": c.code,
                "name": c.name,
                "kind": c.kind,
                "parent": c.parent_code,
                "manager": c.manager,
                "is_active": c.is_active,
                "income": income[c.code],
                "expense": expense[c.code],
                "net": income[c.code] - expense[c.code],
                "budget_expense": spent_budget[c.code] if budget is not None else None,
                "budget_actual": spent_on_budgeted[c.code] if budget is not None else None,
                "postings": lines[c.code],
                "children": sorted(tree - {c.code}),
                "rollup_income": sum((income[x] for x in tree), Z),
                "rollup_expense": sum((expense[x] for x in tree), Z),
            }
        )
    return {
        "enabled": ctx.config.controlling.enabled,
        "fy_start": start,
        "fy_label": fy_label(start),
        "as_of": as_of,
        "rows": rows,
        "unassigned": {"income": income[UNASSIGNED], "expense": expense[UNASSIGNED]},
    }


def cost_centre_pnl(ctx: Ctx, start: date, end: date) -> dict[str, Any]:
    """Income and expense by account and centre for a period, with what is not on any centre."""
    ensure_cost_centres(ctx)
    act = actuals(ctx, start, end)
    accounts = pnl_accounts(ctx)
    centres = list(ctx.session.execute(select(CostCentre).order_by(CostCentre.code)).scalars())
    used_cols = {cc for (_, cc, _, _) in act}
    cols = [c.code for c in centres if c.is_active or c.code in used_cols]
    grid: dict[str, dict[str, Decimal]] = defaultdict(lambda: defaultdict(lambda: Z))
    for (code, cc, _, _), amt in act.items():
        grid[code][cc] += amt
    rows = []
    totals = {k: defaultdict(lambda: Z) for k in ("income", "expense")}
    for code in sorted(grid):
        name, kind, _ = accounts[code]
        by = {c: grid[code][c] for c in cols}
        un = grid[code][UNASSIGNED]
        tot = sum(by.values(), Z) + un
        if not any(by.values()) and un == 0:
            continue
        rows.append({"account": code, "name": name, "type": kind, "by_centre": by, "unassigned": un, "total": tot})
        for c, v in by.items():
            totals[kind][c] += v
        totals[kind][UNASSIGNED] += un
    summary = []
    for c in [*cols, UNASSIGNED]:
        inc, exp = totals["income"][c], totals["expense"][c]
        summary.append({"centre": c or None, "income": inc, "expense": exp, "profit": inc - exp})
    names = {c.code: c.name for c in centres}
    kinds = {c.code: c.kind for c in centres}
    return {
        "start": start,
        "end": end,
        "centres": [{"code": c, "name": names[c], "kind": kinds[c]} for c in cols],
        "rows": rows,
        "summary": summary,
    }


def approved_budget(ctx: Ctx, fy_start: date) -> Budget | None:
    return ctx.session.execute(
        select(Budget).where(Budget.fy_start == fy_start, Budget.status == "approved")
    ).scalar_one_or_none()


def _budget_row(b: Budget) -> dict[str, Any]:
    return {
        "id": str(b.id),
        "name": b.name,
        "fy_start": b.fy_start,
        "fy_label": fy_label(b.fy_start),
        "version": b.version,
        "status": b.status,
        "total": b.total,
        "lines": len(b.lines),
        "prepared_by": b.prepared_by,
        "approved_by": b.approved_by,
        "approved_at": b.approved_at,
        "created_at": b.created_at,
        "notes": b.notes,
    }


def list_budgets(ctx: Ctx) -> list[dict[str, Any]]:
    return [
        _budget_row(b)
        for b in ctx.session.execute(select(Budget).order_by(Budget.fy_start.desc(), Budget.version.desc())).scalars()
    ]


def budget_detail(ctx: Ctx, budget_id: uuid.UUID) -> dict[str, Any]:
    b = ctx.session.get(Budget, budget_id)
    if b is None:
        raise NotFound("budget not found")
    accounts = pnl_accounts(ctx)
    d = _budget_row(b)
    d["months"] = month_starts(b.fy_start)
    d["lines"] = [
        {
            "line_no": bl.line_no,
            "account": bl.account_code,
            "name": accounts.get(bl.account_code, (bl.account_code, "", True))[0],
            "type": accounts.get(bl.account_code, ("", "expense", True))[1],
            "cost_centre": bl.cost_centre,
            "months": [Decimal(m) for m in bl.months],
            "total": bl.total,
        }
        for bl in b.lines
    ]
    return d


def _status(kind: str, budget: Decimal, actual: Decimal, warn: Decimal) -> str:
    if budget == 0:
        return "unbudgeted" if actual else "ok"
    used = actual / budget * 100
    if kind == "income":
        return "behind" if used < warn else "ok"
    if used > 100:
        return "over"
    return "near" if warn <= used < 100 else "ok"


def budget_vs_actual(
    ctx: Ctx, fy_start: date | None = None, through: date | None = None, centre: str | None = None
) -> dict[str, Any]:
    """The approved budget for a year against what was actually booked, up to a month end."""
    ensure_cost_centres(ctx)
    today = ctx.today
    start, end = fy_bounds(ctx, fy_start or today)
    through = min(through or today, end)
    if through < start:
        raise InvalidInput("the date to read up to is before the year starts")
    upto = month_index(start, through)
    budget = approved_budget(ctx, start)
    draft = ctx.session.execute(
        select(Budget).where(Budget.fy_start == start, Budget.status == "draft")
    ).scalar_one_or_none()
    accounts = pnl_accounts(ctx)
    act = actuals(ctx, start, end)
    warn = ctx.config.controlling.warn_at_pct
    months = month_starts(start)
    idx = {(d.year, d.month): i for i, d in enumerate(months)}

    def series(code: str, cc: str | None) -> list[Decimal]:
        out = [Z] * 12
        for (a, c, y, m), amt in act.items():
            if a == code and (cc is None or c == cc) and (y, m) in idx:
                out[idx[(y, m)]] += amt
        return out

    rows: list[dict[str, Any]] = []
    covered_whole: set[str] = set()
    covered_split: set[tuple[str, str]] = set()
    for bl in budget.lines if budget else []:
        if centre and bl.cost_centre != centre:
            continue
        name, kind, _ = accounts.get(bl.account_code, (bl.account_code, "expense", True))
        if bl.cost_centre:
            covered_split.add((bl.account_code, bl.cost_centre))
        else:
            covered_whole.add(bl.account_code)
        rows.append(
            _bva_row(
                bl.account_code,
                name,
                kind,
                bl.cost_centre,
                [Decimal(m) for m in bl.months],
                series(bl.account_code, bl.cost_centre),
                upto,
                warn,
            )
        )
    # Actuals that no budget line covers: they still count, so the totals add up to the books.
    extra: dict[tuple[str, str], list[Decimal]] = {}
    for (a, c, y, m), amt in act.items():
        if (y, m) not in idx or amt == 0:
            continue
        if a in covered_whole or (a, c) in covered_split:
            continue
        if centre and c != centre:
            continue
        extra.setdefault((a, c), [Z] * 12)[idx[(y, m)]] += amt
    for (a, c), s in sorted(extra.items()):
        name, kind, _ = accounts[a]
        if sum(s[: upto + 1], Z) == 0:
            continue
        rows.append(_bva_row(a, name, kind, c or None, [Z] * 12, s, upto, warn))
    rows.sort(key=lambda r: (r["type"] != "income", r["account"], r["cost_centre"] or ""))
    monthly = []
    for i, d in enumerate(months):
        monthly.append(
            {
                "month": d,
                "closed": i <= upto,
                "budget_income": sum((r["months_budget"][i] for r in rows if r["type"] == "income"), Z),
                "budget_expense": sum((r["months_budget"][i] for r in rows if r["type"] == "expense"), Z),
                "actual_income": sum((r["months_actual"][i] for r in rows if r["type"] == "income"), Z)
                if i <= upto
                else None,
                "actual_expense": sum((r["months_actual"][i] for r in rows if r["type"] == "expense"), Z)
                if i <= upto
                else None,
            }
        )
    tot = {}
    for kind in ("income", "expense"):
        rs = [r for r in rows if r["type"] == kind]
        tot[kind] = {
            "budget_ytd": sum((r["budget_ytd"] for r in rs), Z),
            "actual_ytd": sum((r["actual_ytd"] for r in rs), Z),
            "budget_year": sum((r["budget_year"] for r in rs), Z),
        }
    return {
        "fy_start": start,
        "fy_end": end,
        "fy_label": fy_label(start),
        "through": through,
        "months_elapsed": upto + 1,
        "centre": centre,
        "warn_at_pct": warn,
        "budget": _budget_row(budget) if budget else None,
        "draft": _budget_row(draft) if draft else None,
        "rows": rows,
        "monthly": monthly,
        "totals": tot,
        "profit": {
            "budget_ytd": tot["income"]["budget_ytd"] - tot["expense"]["budget_ytd"],
            "actual_ytd": tot["income"]["actual_ytd"] - tot["expense"]["actual_ytd"],
        },
        "flags": {
            "over": sum(1 for r in rows if r["status"] == "over"),
            "near": sum(1 for r in rows if r["status"] == "near"),
            "unbudgeted": sum(1 for r in rows if r["status"] == "unbudgeted"),
        },
    }


def _bva_row(
    code: str,
    name: str,
    kind: str,
    cc: str | None,
    budget: list[Decimal],
    actual: list[Decimal],
    upto: int,
    warn: Decimal,
) -> dict[str, Any]:
    b_ytd = sum(budget[: upto + 1], Z)
    a_ytd = sum(actual[: upto + 1], Z)
    # Variance in the reader's favour is positive: spending under budget, or earning over it.
    variance = (a_ytd - b_ytd) if kind == "income" else (b_ytd - a_ytd)
    return {
        "account": code,
        "name": name,
        "type": kind,
        "cost_centre": cc,
        "budget_ytd": b_ytd,
        "actual_ytd": a_ytd,
        "variance": variance,
        "used_pct": (a_ytd / b_ytd * 100).quantize(Decimal("0.1")) if b_ytd else None,
        "budget_year": sum(budget, Z),
        "status": _status(kind, b_ytd, a_ytd, warn),
        "months_budget": budget,
        "months_actual": [a if i <= upto else Z for i, a in enumerate(actual)],
    }


def suggest_budget(ctx: Ctx, fy_start: date, uplift_pct: Decimal = Z) -> dict[str, Any]:
    """A starting budget from last year's actuals, month by month, raised by ``uplift_pct``."""
    ensure_cost_centres(ctx)
    start, _ = fy_bounds(ctx, fy_start)
    prev_start, prev_end = fy_bounds(ctx, date(start.year - 1, start.month, 1))
    act = actuals(ctx, prev_start, prev_end)
    accounts = pnl_accounts(ctx)
    keepers = controlled(ctx)
    factor = 1 + uplift_pct / 100
    prev_idx = {(d.year, d.month): i for i, d in enumerate(month_starts(prev_start))}
    grid: dict[tuple[str, str], list[Decimal]] = {}
    for (a, c, y, m), amt in act.items():
        if a in keepers or not accounts[a][2]:
            continue
        grid.setdefault((a, c), [Z] * 12)[prev_idx[(y, m)]] += amt
    lines = []
    for (a, c), months in sorted(grid.items()):
        scaled = [max((v * factor).quantize(Decimal("1")), Z) for v in months]
        if not any(scaled):
            continue
        lines.append(
            {
                "account": a,
                "name": accounts[a][0],
                "type": accounts[a][1],
                "cost_centre": c or None,
                "months": scaled,
                "total": sum(scaled, Z),
            }
        )
    return {
        "fy_start": start,
        "fy_label": fy_label(start),
        "based_on": fy_label(prev_start),
        "uplift_pct": uplift_pct,
        "lines": lines,
    }
