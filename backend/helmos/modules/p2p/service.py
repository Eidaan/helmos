"""Procure-to-Pay rules that more than one command (or an agent) needs.

TDS on supplier bills follows the public rules in a simple form:

* The tax is worked out on the bill's value before GST (GST shown separately is left out).
* A section applies to a bill when the bill is above the section's ``single`` limit, or when
  the supplier's bills under that section this financial year go above ``annual``. When the
  year's total first crosses ``annual``, the earlier bills that had no tax deducted are caught
  up on this bill.
* With ``excess_only`` (purchase of goods) only the part above ``annual`` is taxed.
* A person's or HUF's PAN takes ``rate_individual`` where the section has one; no PAN on
  record takes ``no_pan_rate``.
"""

from __future__ import annotations

import datetime as dt
import uuid
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import func, select

from ...kernel.context import Ctx
from ...kernel.errors import InvalidInput, InvalidState, NotFound
from ...kernel.money import inr
from ...kernel.numbering import fiscal_year
from ..ledger.models import Account
from ..ledger.service import seed_accounts
from .models import PurchaseBill, Supplier

Z = Decimal("0")
CENT = Decimal("0.01")
RUPEE = Decimal("1")
OPEN_BILL = ("unpaid", "partly_paid")


def money(v: Decimal) -> Decimal:
    return v.quantize(CENT, rounding=ROUND_HALF_UP)


def require_enabled(ctx: Ctx) -> None:
    if not ctx.config.purchasing.enabled:
        raise InvalidState("purchasing is switched off for this company")


def supplier(ctx: Ctx, sid: uuid.UUID, *, lock: bool = False) -> Supplier:
    q = select(Supplier).where(Supplier.id == sid)
    if lock:
        q = q.with_for_update()
    s = ctx.session.execute(q).scalar_one_or_none()
    if s is None:
        raise NotFound("supplier not found")
    return s


def mask(account: str | None) -> str:
    """Bank account numbers are shown by their last four digits only."""
    if not account:
        return ""
    return "XXXX" + account[-4:]


def paid_to(s: Supplier) -> str:
    if not s.bank_account:
        return ""
    return f"{s.bank_name} {mask(s.bank_account)} ({s.bank_ifsc})".strip()


def bank_changed_days(ctx: Ctx, s: Supplier) -> int | None:
    """Days since the supplier's bank details last changed; None when they never changed."""
    if s.bank_changed_at is None:
        return None
    return max((ctx.now - s.bank_changed_at).days, 0)


def recently_changed(ctx: Ctx, s: Supplier) -> bool:
    d = bank_changed_days(ctx, s)
    return d is not None and d < ctx.config.purchasing.bank_cooling_days


def intra_state(ctx: Ctx, supplier_state: str) -> bool:
    """Goods and services bought for this company's own place of business."""
    return supplier_state == ctx.config.company.state_code


def ensure_accounts(ctx: Ctx) -> None:
    """Companies set up before purchasing existed get its accounts on first use."""
    m = ctx.config.coa.mapping
    want = {m[k] for k in ("payable", "purchases", "price_variance", "tds_payable", "rcm_payable", "gst_not_claimable")}
    have = set(ctx.session.execute(select(Account.code).where(Account.code.in_(want))).scalars())
    if want - have:
        seed_accounts(ctx, ctx.config)


def due_date(ctx: Ctx, s: Supplier, bill_date: dt.date, accepted_on: dt.date) -> dt.date:
    """Payment terms from the supplier's invoice date, never later than the MSME limit for a
    registered micro or small supplier (counted from when the goods or bill were accepted)."""
    due = bill_date + dt.timedelta(days=s.payment_terms_days)
    if s.msme:
        due = min(due, accepted_on + dt.timedelta(days=ctx.config.purchasing.msme_max_days))
    return due


def msme_deadline(ctx: Ctx, accepted_on: dt.date) -> dt.date:
    return accepted_on + dt.timedelta(days=ctx.config.purchasing.msme_max_days)


def fy_start(ctx: Ctx, d: dt.date) -> dt.date:
    m = ctx.config.company.fiscal_year_start_month
    a, _ = fiscal_year(d, m)
    return dt.date(a, m, 1)


def tds_due(ctx: Ctx, period: str) -> dt.date:
    """Deposit date for tax deducted in ``period`` (YYYY-MM): the due day of the next month,
    and 30 April for tax deducted in March."""
    y, mth = int(period[:4]), int(period[5:7])
    if mth == 3:
        return dt.date(y, 4, 30)
    ny, nm = (y + 1, 1) if mth == 12 else (y, mth + 1)
    return dt.date(ny, nm, ctx.config.purchasing.tds_due_day)


@dataclass
class TdsResult:
    section: str | None
    rate: Decimal = Z
    base: Decimal = Z
    amount: Decimal = Z
    note: str = ""
    detail: dict[str, Any] = field(default_factory=dict)


def section_for(ctx: Ctx, s: Supplier, asked: str | None) -> str | None:
    if asked == "none":
        return None
    sec = asked or s.tds_section
    if sec is None:
        return None
    conf = ctx.config.purchasing.tds.get(sec)
    if conf is None:
        raise InvalidInput(f"TDS section {sec} is not set up in this company's purchasing settings")
    return sec if conf.enabled else None


def tds_for(
    ctx: Ctx, s: Supplier, section: str | None, taxable: Decimal, on: dt.date, *, exclude: uuid.UUID | None = None
) -> TdsResult:
    if section is None:
        return TdsResult(None)
    conf = ctx.config.purchasing.tds[section]
    q = select(
        func.coalesce(func.sum(PurchaseBill.subtotal), 0),
        func.coalesce(func.sum(PurchaseBill.tds_base), 0),
        func.coalesce(func.sum(PurchaseBill.tds_amount), 0),
    ).where(
        PurchaseBill.supplier_id == s.id,
        PurchaseBill.tds_section == section,
        PurchaseBill.status.in_(("unpaid", "partly_paid", "paid")),
        PurchaseBill.date >= fy_start(ctx, on),
        PurchaseBill.date <= on,
    )
    if exclude is not None:
        q = q.where(PurchaseBill.id != exclude)
    before, taxed_before, tax_before = (Decimal(str(v)) for v in ctx.session.execute(q).one())
    year = before + taxable
    if s.pan:
        person = s.pan[3] in ("P", "H")
        rate = conf.rate_individual if (person and conf.rate_individual is not None) else conf.rate
    else:
        rate = ctx.config.purchasing.no_pan_rate
    detail = {"year_before": str(before), "year_with_this": str(year), "taxed_before": str(taxed_before)}
    if conf.excess_only:
        limit = conf.annual or Z
        base = min(taxable, max(year - limit, Z))  # earlier bills already carried their own excess
        if base <= 0:
            return TdsResult(
                section, rate, Z, Z, f"{section}: the year's purchases are within {inr(round(limit))}", detail
            )
        amount = money(base * rate / 100)
        return TdsResult(
            section, rate, base, amount, f"{section} at {rate}% on {inr(base)} above the yearly limit", detail
        )
    over_single = conf.single is not None and taxable > conf.single
    over_annual = conf.annual is not None and year > conf.annual
    if not (over_single or over_annual):
        return TdsResult(section, rate, Z, Z, f"{section}: below the limits so far this year", detail)
    base = taxable
    note = f"{section} at {rate}%"
    if over_annual and conf.annual is not None and before - taxed_before > 0:
        # The year just went over the limit: earlier bills with nothing deducted are taxed now.
        catch_up = before - taxed_before
        base += catch_up
        note += f", including {inr(catch_up)} of earlier bills this year that had nothing deducted"
    if not s.pan:
        note += " (no PAN on record, so the higher rate applies)"
    amount = money(base * rate / 100)
    detail["tax_before"] = str(tax_before)
    return TdsResult(section, rate, base, amount, note, detail)
