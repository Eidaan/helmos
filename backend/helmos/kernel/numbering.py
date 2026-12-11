"""Gap-free numbering series per document type and fiscal year."""

from __future__ import annotations

from datetime import date

from sqlalchemy import text

from .context import Ctx


def fiscal_year(d: date, start_month: int) -> tuple[int, int]:
    start = d.year if d.month >= start_month else d.year - 1
    return start, start + 1


def fy_label(d: date, start_month: int) -> str:
    a, b = fiscal_year(d, start_month)
    if start_month == 1:
        return str(a)
    return f"{a % 100:02d}-{b % 100:02d}"


def next_number(ctx: Ctx, key: str, on: date | None = None) -> str:
    pattern = ctx.config.numbering[key]
    fy = fy_label(on or ctx.today, ctx.config.company.fiscal_year_start_month)
    series = f"{key}:{fy}" if "{fy}" in pattern else key
    seq = ctx.session.execute(
        text(
            "INSERT INTO number_series (id, tenant_id, key, next_value) "
            "VALUES (gen_random_uuid(), :t, :k, 2) "
            "ON CONFLICT (tenant_id, key) DO UPDATE SET next_value = number_series.next_value + 1 "
            "RETURNING next_value - 1"
        ),
        {"t": ctx.tenant_id, "k": series},
    ).scalar_one()
    return pattern.format(seq=seq, fy=fy)
