"""Loading a company's effective configuration."""

from __future__ import annotations

import uuid
from typing import Any

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import audit
from .config import CompanyConfig, deep_merge, effective_config
from .context import Ctx
from .errors import InvalidInput, NotFound
from .models import CompanySettings, Tenant


def load_config(session: Session, tenant_id: uuid.UUID) -> CompanyConfig:
    tenant = session.get(Tenant, tenant_id)
    if tenant is None:
        raise NotFound("company not found")
    row = session.execute(select(CompanySettings)).scalar_one_or_none()
    return effective_config(tenant.pack, row.overrides if row else {})


def validated(pack: str, overrides: dict[str, Any]) -> CompanyConfig:
    """The effective config for ``pack`` plus ``overrides``, or InvalidInput saying what is wrong."""
    try:
        return effective_config(pack, overrides)
    except ValidationError as exc:
        first = exc.errors(include_url=False)[0]
        where = ".".join(str(x) for x in first.get("loc", ()))
        msg = str(first.get("msg", "")).removeprefix("Value error, ")
        raise InvalidInput(f"invalid settings: {where + ' ' if where else ''}{msg}") from exc


def current_overrides(ctx: Ctx) -> dict[str, Any]:
    row = ctx.session.execute(select(CompanySettings)).scalar_one_or_none()
    return dict(row.overrides or {}) if row else {}


def update_overrides(
    ctx: Ctx, patch: dict[str, Any], reason: str, *, replace: bool = False, pack: str | None = None
) -> CompanyConfig:
    """Deep-merge ``patch`` into the company overrides after validating the result.

    With ``replace`` the patch becomes the whole override set. ``pack`` moves the company to
    another industry pack; callers check that nothing has been booked yet.
    """
    tenant = ctx.session.get(Tenant, ctx.tenant_id)
    assert tenant is not None
    row = ctx.session.execute(select(CompanySettings)).scalar_one_or_none()
    if row is None:
        row = CompanySettings(tenant_id=ctx.tenant_id, overrides={}, version=0)
        ctx.session.add(row)
    merged = patch if replace else deep_merge(row.overrides or {}, patch)
    cfg = validated(pack or tenant.pack, merged)
    if pack and pack != tenant.pack:
        tenant.pack = pack
    row.overrides = audit.jsonable(merged)
    row.version = (row.version or 0) + 1
    ctx.session.flush()
    audit.record(
        ctx,
        "kernel.update_settings",
        doc_type="company_settings",
        doc_id=str(row.id),
        payload={
            "patch": audit.jsonable(patch),
            "reason": reason,
            "version": row.version,
            "replace": replace,
            "pack": tenant.pack,
        },
    )
    ctx.config = cfg
    return cfg
